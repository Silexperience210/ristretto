"""Quantum exposure audit: which coins of another wallet a quantum computer could take, and a PSBT that moves those
into a Ristretto vault.

A coin is exposed when its public key is on chain:
  * P2PK outputs write the public key in the output itself;
  * Taproot outputs (bc1p...) are the key, tweaked: anyone sees it;
  * any address that has already been spent from showed its public key in that spend, so what is left on it, or paid
    to it later, is exposed.
Coins on P2PKH, P2WPKH, P2SH-P2WPKH or P2WSH addresses never spent from keep their key behind a hash: they are safe at
rest (only the time between the broadcast of their spend and its confirmation is exposed).

Two depths:
  * quick: Bitcoin Core's scantxoutset reads the set of unspent coins (no wallet, no index, minutes on mainnet, works
    on a pruned node). It knows the script types, not the history: the hidden-key coins are "to check".
  * full: a watch-only wallet of the node rescans the chain from a year, and finds every address already spent from.

The migration is an unsigned PSBT (BIP174) paying the chosen coins, less the fee, to one fresh Ristretto vault. The
wallet that owns the coins signs it (Sparrow, Electrum, a hardware wallet...); Ristretto finalizes, checks that every
output pays its vault, has the node test it, and broadcasts it.
"""
import base64
import hashlib
import math
import re
import threading
import time

from .node import RPCError, sats

AUDIT_WALLET = 'ristretto-audit'
RANGE = 999                  # addresses 0..999 on each chain of an xpub

# BIP32 serialization versions: (network, script types) for each prefix; Core only reads xpub/tpub
VERSIONS = {
    bytes.fromhex('0488b21e'): ('main', 'x', ('pkh', 'sh-wpkh', 'wpkh', 'tr')),
    bytes.fromhex('049d7cb2'): ('main', 'y', ('sh-wpkh',)),
    bytes.fromhex('04b24746'): ('main', 'z', ('wpkh',)),
    bytes.fromhex('043587cf'): ('test', 't', ('pkh', 'sh-wpkh', 'wpkh', 'tr')),
    bytes.fromhex('044a5262'): ('test', 'u', ('sh-wpkh',)),
    bytes.fromhex('045f1cf6'): ('test', 'v', ('wpkh',)),
}
XPUB = bytes.fromhex('0488b21e')
TPUB = bytes.fromhex('043587cf')

# the most virtual bytes an input of each kind takes, signed
INPUT_VSIZE = {'pkh': 148, 'sh-wpkh': 91, 'wpkh': 68, 'tr': 58, 'pk': 114}
WRAP = {'pkh': 'pkh({})', 'sh-wpkh': 'sh(wpkh({}))', 'wpkh': 'wpkh({})', 'tr': 'tr({})'}
KIND_NAMES = {'pk': 'P2PK', 'pkh': 'P2PKH (1…)', 'sh-wpkh': 'P2SH-P2WPKH (3…)', 'wpkh': 'P2WPKH (bc1q…)',
              'tr': 'Taproot (bc1p…)', 'wsh': 'P2WSH (bc1q… long)', 'sh': 'P2SH (3…)', 'other': 'autre'}

B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'


class AuditError(ValueError):
    pass


def b58decode_check(s):
    n = 0
    for c in s:
        if c not in B58:
            raise AuditError('caractère invalide dans la clé étendue')
        n = n * 58 + B58.index(c)
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    raw = b'\0' * (len(s) - len(s.lstrip('1'))) + raw
    data, check = raw[:-4], raw[-4:]
    if hashlib.sha256(hashlib.sha256(data).digest()).digest()[:4] != check:
        raise AuditError('clé étendue invalide (somme de contrôle)')
    return data


def b58encode_check(data):
    data += hashlib.sha256(hashlib.sha256(data).digest()).digest()[:4]
    n = int.from_bytes(data, 'big')
    out = ''
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return '1' * (len(data) - len(data.lstrip(b'\0'))) + out


def chain_of(network):
    return 'main' if network == 'main' else 'test'


def kind_of(desc):
    """The kind of output from the descriptor Core infers for it."""
    d = desc.split('#')[0]
    for prefix, k in (('pk(', 'pk'), ('pkh(', 'pkh'), ('sh(wpkh(', 'sh-wpkh'), ('wpkh(', 'wpkh'), ('tr(', 'tr'),
                      ('rawtr(', 'tr'), ('wsh(', 'wsh'), ('sh(', 'sh')):
        if d.startswith(prefix):
            return k
    return 'other'


def kind_of_spk(spk_hex):
    s = bytes.fromhex(spk_hex)
    if len(s) == 34 and s[0] == 0x51 and s[1] == 0x20:
        return 'tr'
    if len(s) == 22 and s[:2] == b'\x00\x14':
        return 'wpkh'
    if len(s) == 34 and s[:2] == b'\x00\x20':
        return 'wsh'
    if len(s) == 25 and s[:3] == b'\x76\xa9\x14':
        return 'pkh'
    if len(s) == 23 and s[0] == 0xa9:
        return 'sh'
    if len(s) in (35, 67) and s[-1] == 0xac:
        return 'pk'
    return 'other'


def parse_sources(text, network, node):
    """The descriptors to scan for what the user pasted: extended public keys (xpub, ypub, zpub, tpub, upub, vpub,
    account level), output descriptors (as Sparrow, Specter or Bitcoin Core export them) or addresses, one per line."""
    out, labels = [], []
    for line in [l.strip() for l in text.replace(',', '\n').splitlines()]:
        if not line or line.startswith('//'):
            continue
        if '(' in line:
            body = line.split('#')[0].strip()
            # multipath <0;1> (BIP389) becomes the two chains
            m = re.search(r'<(\d+);(\d+)>', body)
            bodies = [body.replace(m.group(0), m.group(1)), body.replace(m.group(0), m.group(2))] if m else [body]
            for b in bodies:
                try:
                    info = node.call('getdescriptorinfo', b)
                except RPCError as e:
                    raise AuditError(f'descripteur refusé par le nœud : {e.message}')
                out.append({'desc': info['descriptor'], 'range': RANGE if info['isrange'] else None})
            labels.append(_short(body))
        elif re.match(r'^[xyztuv]pub[1-9A-HJ-NP-Za-km-z]{100,}$', line):
            data = b58decode_check(line)
            if len(data) != 78 or data[:4] not in VERSIONS:
                raise AuditError('clé étendue inconnue (xpub, ypub, zpub, tpub, upub ou vpub attendue)')
            net, letter, kinds = VERSIONS[data[:4]]
            if net != chain_of(network):
                raise AuditError(f'{letter}pub de {"mainnet" if net == "main" else "testnet"} sur un nœud {network}')
            key = b58encode_check((XPUB if net == 'main' else TPUB) + data[4:])
            for k in kinds:
                for chain in (0, 1):
                    d = WRAP[k].format(f'{key}/{chain}/*')
                    out.append({'desc': node.call('getdescriptorinfo', d)['descriptor'], 'range': RANGE})
            labels.append(_short(line))
        else:
            try:
                v = node.call('validateaddress', line)
            except RPCError:
                v = {'isvalid': False}
            if not v.get('isvalid'):
                raise AuditError(f'ni adresse, ni clé étendue, ni descripteur : {_short(line)}')
            out.append({'desc': node.call('getdescriptorinfo', f'addr({line})')['descriptor'], 'range': None})
            labels.append(_short(line))
    if not out:
        raise AuditError('colle une xpub, un descripteur ou des adresses')
    return out, labels


def _short(s, n=14):
    return s if len(s) <= 2 * n + 1 else f'{s[:n]}…{s[-n:]}'


def scan_objects(sources):
    return [{'desc': s['desc'], 'range': [0, s['range']]} if s['range'] is not None else s['desc'] for s in sources]


class Audit:
    """One audit at a time, run in the background; its result stays until the next one."""

    def __init__(self, node, network, notify=None):
        self.node, self.network, self.notify = node, network, notify
        self.state = None
        self._lock = threading.Lock()

    def view(self):
        return self.state

    def start(self, text, full=False, since_year=None):
        with self._lock:
            if self.state and self.state['state'] in ('scanning', 'rescanning'):
                raise AuditError('un audit est déjà en cours')
            sources, labels = parse_sources(text, self.network, self.node)
            self.state = {'state': 'scanning', 'started': int(time.time()), 'progress': 0, 'labels': labels,
                          'full': bool(full), 'since_year': since_year, 'sources': sources, 'coins': [],
                          'summary': None, 'error': None, 'migration': None}
        threading.Thread(target=self._run, daemon=True).start()
        return self.state

    def cancel(self):
        if self.state and self.state['state'] == 'scanning':
            try:
                self.node.call('scantxoutset', 'abort')
            except Exception:
                pass

    def _progress(self, stop):
        while not stop.is_set():
            try:
                if self.state['state'] == 'scanning':
                    s = self.node.call('scantxoutset', 'status')
                    if s:
                        self.state['progress'] = float(s.get('progress', 0)) / 100
                elif self.state['state'] == 'rescanning' and getattr(self, '_audit_wallet', None):
                    info = self.node.call('getwalletinfo', wallet=self._audit_wallet)
                    sc = info.get('scanning')
                    if isinstance(sc, dict):
                        self.state['progress'] = float(sc.get('progress', 0))
            except Exception:
                pass
            stop.wait(1)

    def _run(self):
        st = self.state
        stop = threading.Event()
        threading.Thread(target=self._progress, args=(stop,), daemon=True).start()
        try:
            r = self.node.call('scantxoutset', 'start', scan_objects(st['sources']), timeout=7200)
            if not r or r.get('success') is not True:
                raise AuditError('analyse interrompue')
            st['height'] = r.get('height')
            coins = []
            for u in r['unspents']:
                k = kind_of(u.get('desc', '')) if u.get('desc') else kind_of_spk(u['scriptPubKey'])
                if k == 'other':
                    k = kind_of_spk(u['scriptPubKey'])
                coins.append({'txid': u['txid'], 'vout': u['vout'], 'amount': sats(u['amount']), 'spk': u['scriptPubKey'],
                              'kind': k, 'desc': u.get('desc'), 'height': u.get('height'),
                              'coinbase': bool(u.get('coinbase')), 'address': self._address(u['scriptPubKey'])})
            revealed = None
            if st['full']:
                st['state'], st['progress'] = 'rescanning', 0
                revealed = self._history(st['sources'], st['since_year'])
            for c in coins:
                c['exposed'], c['reason'] = self._judge(c, revealed)
            coins.sort(key=lambda c: (not c['exposed'], -c['amount']))
            st['coins'] = coins
            st['summary'] = self._summary(coins, revealed is not None)
            st['state'], st['progress'] = 'done', 1
            st['finished'] = int(time.time())
            if self.notify:
                s = st['summary']
                self.notify('audit', 'Audit quantique terminé',
                            f'{s["exposed"]["count"]} pièce(s) exposée(s) sur {s["total"]["count"]}', amount=s['exposed']['amount'])
        except Exception as e:
            st['state'], st['error'] = 'error', str(e)
        finally:
            stop.set()

    def _address(self, spk):
        try:
            return self.node.call('decodescript', spk).get('address')
        except Exception:
            return None

    @staticmethod
    def _judge(c, revealed):
        k = c['kind']
        if k == 'pk':
            return True, 'la clé publique est écrite dans la sortie (P2PK)'
        if k == 'tr':
            return True, 'la clé Taproot est visible dans l’adresse'
        if revealed is not None and c['address'] in revealed:
            return True, 'cette adresse a déjà servi à dépenser : sa clé publique est sur la blockchain'
        if k == 'other':
            return None, 'type de sortie inconnu'
        if revealed is None:
            return None, 'clé cachée par un hachage, sauf si l’adresse a déjà servi à dépenser (analyse complète pour le savoir)'
        return False, 'clé cachée par un hachage : protégée tant que l’adresse n’a jamais dépensé'

    @staticmethod
    def _summary(coins, full):
        def agg(cs):
            return {'count': len(cs), 'amount': sum(c['amount'] for c in cs)}
        kinds = {}
        for c in coins:
            kinds.setdefault(c['kind'], []).append(c)
        return {'total': agg(coins), 'exposed': agg([c for c in coins if c['exposed'] is True]),
                'safe': agg([c for c in coins if c['exposed'] is False]),
                'unknown': agg([c for c in coins if c['exposed'] is None]), 'full': full,
                'kinds': {k: dict(agg(v), name=KIND_NAMES.get(k, k)) for k, v in kinds.items()}}

    def _history(self, sources, since_year):
        """Addresses already spent from, found by a throwaway watch-only wallet of the node rescanning the chain from
        January 1st of `since_year` (from the genesis block without it)."""
        node = self.node
        name = f'{AUDIT_WALLET}-{int(time.time())}'
        node.call('createwallet', name, True, True, '', False, True, False)
        self._audit_wallet = name
        ts = int(time.mktime((int(since_year), 1, 1, 0, 0, 0, 0, 0, -1))) if since_year else 0
        reqs = [dict({'desc': s['desc'], 'timestamp': ts, 'watchonly': True},
                     **({'range': [0, s['range']]} if s['range'] is not None else {})) for s in sources]
        try:
            res = node.call('importdescriptors', reqs, wallet=name, timeout=86400)
            bad = [r for r in res if not r.get('success')]
            if bad:
                raise AuditError(f'import refusé par le nœud : {bad[0].get("error")}')
            owned, spent, seen = {}, set(), set()
            for e in node.call('listtransactions', '*', 1000000, 0, True, wallet=name):
                if e['txid'] in seen:
                    continue
                seen.add(e['txid'])
                t = node.call('gettransaction', e['txid'], True, True, wallet=name)['decoded']
                for o in t['vout']:
                    a = o['scriptPubKey'].get('address')
                    if a:
                        owned[(t['txid'], o['n'])] = a
                for i in t['vin']:
                    if i.get('txid') is not None:
                        spent.add((i['txid'], i['vout']))
            return {owned[o] for o in spent if o in owned}
        finally:
            try:
                node.call('unloadwallet', name)
            except Exception:
                pass

    # ------------------------------------------------------------------ migration
    def migration_psbt(self, outpoints, vault, feerate):
        """An unsigned PSBT paying the chosen coins, less the fee, to `vault` (its address)."""
        st = self.state
        if not st or st['state'] != 'done':
            raise AuditError('lance d’abord un audit')
        chosen = [c for c in st['coins'] if f'{c["txid"]}:{c["vout"]}' in set(outpoints)]
        if not chosen:
            raise AuditError('choisis au moins une pièce')
        bad = [c for c in chosen if c['kind'] not in INPUT_VSIZE]
        if bad:
            raise AuditError(f'type non pris en charge pour la migration : {KIND_NAMES.get(bad[0]["kind"])}')
        immature = [c for c in chosen if c['coinbase'] and st.get('height') and st['height'] - (c['height'] or 0) < 100]
        if immature:
            raise AuditError('une récompense de minage de moins de 100 blocs ne peut pas encore être dépensée')
        total = sum(c['amount'] for c in chosen)
        vsize = 11 + sum(INPUT_VSIZE[c['kind']] for c in chosen) + 43
        fee = math.ceil(vsize * float(feerate))
        if total - fee < 20_000:
            raise AuditError(f'après {fee} sats de frais, il resterait moins de 20 000 sats : un coffre ne vaudrait pas son coût')
        inputs = [{'txid': c['txid'], 'vout': c['vout']} for c in chosen]
        psbt = self.node.call('createpsbt', inputs, [{vault['address']: f'{(total - fee) / 1e8:.8f}'}], 0, True)
        try:
            psbt = self.node.call('utxoupdatepsbt', psbt, scan_objects(st['sources']))
        except RPCError:
            psbt = self.node.call('utxoupdatepsbt', psbt)
        st['migration'] = {'psbt': psbt, 'vault': vault['i'], 'address': vault['address'], 'inputs': inputs,
                           'total': total, 'fee': fee, 'amount': total - fee, 'vsize': vsize, 'feerate': float(feerate),
                           'created': int(time.time()), 'txid': None}
        return st['migration']

    def finalize(self, signed, vault_spk):
        """The PSBT signed by the coins' wallet (base64, or the raw bytes of a .psbt file): finalized, checked to pay
        only the vault, tested by the node, broadcast."""
        st = self.state
        mig = st and st.get('migration')
        if not mig:
            raise AuditError('aucune migration préparée')
        if isinstance(signed, (bytes, bytearray)):
            signed = base64.b64encode(signed).decode()
        signed = str(signed).strip()
        fin = self.node.call('finalizepsbt', signed, True)
        if not fin.get('complete'):
            raise AuditError('la PSBT n’est pas entièrement signée : signe toutes les entrées dans ton wallet')
        tx = self.node.call('decoderawtransaction', fin['hex'])
        ins = {(i['txid'], i['vout']) for i in tx['vin']}
        if ins != {(i['txid'], i['vout']) for i in mig['inputs']}:
            raise AuditError('les entrées ne sont pas celles de la migration préparée')
        if len(tx['vout']) != 1 or tx['vout'][0]['scriptPubKey']['hex'] != vault_spk or \
                sats(tx['vout'][0]['value']) != mig['amount']:
            raise AuditError('la transaction ne paie pas exactement le coffre prévu : rien n’est diffusé')
        acc = self.node.call('testmempoolaccept', [fin['hex']])[0]
        if not acc.get('allowed'):
            raise AuditError('le nœud refuse la transaction : ' + str(acc.get('reject-reason')))
        txid = self.node.call('sendrawtransaction', fin['hex'])
        mig['txid'] = txid
        return mig
