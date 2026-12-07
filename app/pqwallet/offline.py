"""Offline signing: the phrase never touches a machine on the network.

Two copies of Ristretto work together:
  * the signer, on a computer kept off the network (`python3 -m pqwallet.server --offline`, or the image with
    `--offline`): it holds the phrase, derives the vaults, signs. It never talks to a node.
  * the read-only wallet, on Umbrel: it holds only the vaults' public data (addresses, sizes), watches the chain
    through the node, plans payments, and broadcasts what the signer signed.

Files go between them on a USB key (a signed PQSB spend is about 4.5 kB: too big for one QR code):
  pack     signer → Umbrel   the public data of vaults (to create the read-only wallet, and later to add addresses)
  request  Umbrel → signer   what to sign: the vault, the transaction that funded it (whole), the outputs
  signed   signer → Umbrel   the signed transactions, their proofs, and new addresses

The signer trusts nothing in a request: a compromised Umbrel could lie. It recomputes the funding transaction's id
from its bytes and reads the vault's amount and script there itself (a wrong amount would make it reveal a vault's
openings for nothing); it derives the change vault from its own phrase (a change sent elsewhere would be theft); it
checks that the address shown is the script paid. It signs each vault once: a second request for a vault it signed
is refused, unless it is the very same, which gets the very same transaction back.

The read-only wallet trusts nothing in a signed file either: it checks that each transaction is the one it asked for,
then runs the checks again itself (Espresso's script model, Bitcoin Core's consensus library, a copy changed by one
satoshi), then has its node test it, and only then broadcasts.
"""
import hashlib
import json
import math
import threading
import time

from . import bip39, derive, vaultcrypt
from qsb2 import p2wsh_pins
from qsb2.tx import parse_tx, script_of_address, dust

PACK, REQUEST, SIGNED = 'ristretto-pack', 'ristretto-request', 'ristretto-signed'
SIGNER_POOL = 100            # vaults a new signer derives and exports at once
PACK_TOPUP = 40              # new addresses sent back with each signed file
MAX_LEGS = 20


class OfflineError(ValueError):
    pass


def fingerprint(network, level, address0):
    return hashlib.sha256(f'{network}/{level}/{address0}'.encode()).hexdigest()[:8]


def leg_hash(req, leg):
    """What makes two requests for a vault the same spend."""
    keep = {'funding': leg['funding'], 'dest_spk': req['dest_spk'], 'amount': leg['amount'], 'fee': leg['fee'],
            'absorbed': leg.get('absorbed', 0), 'change': leg.get('change') and
            {k: leg['change'][k] for k in ('i', 'spk', 'amount')}, 'kind': leg.get('kind', 'pay')}
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()


class OfflineMixin:
    """Methods of Wallet for the two offline modes (state['mode']: 'signer' or 'watch'; 'hot' otherwise)."""

    @property
    def mode(self):
        return (self.state or {}).get('mode', 'hot')

    def _need(self, mode, what):
        if self.mode != mode:
            names = {'hot': 'un wallet complet', 'watch': 'un wallet en lecture seule', 'signer': 'le signataire hors ligne'}
            raise self.Error(f'{what} : seulement pour {names[mode]}')

    # ================================================================ signer
    def create_signer(self, password, network, words=None, token=None, restore=False, level=None):
        """A signer: no node. `network` is chosen by the user (main, test, signet, regtest)."""
        level = int(level or self.level_default)
        if level not in p2wsh_pins.LEVELS:
            raise self.Error('niveau inconnu')
        if network not in ('main', 'test', 'signet', 'regtest'):
            raise self.Error('réseau inconnu')
        if self.test_limits and network == 'main':
            raise self.Error('les limites de test ne sont jamais utilisées sur mainnet')
        with self.lock:
            if self.store.exists():
                raise self.Error('un wallet existe déjà ici')
            words = self._checked_words(words, token, restore)
            box = vaultcrypt.seal({'words': words}, password)
            self.state = {'version': 1, 'mode': 'signer', 'network': network, 'created': int(time.time()),
                          'birth': {'height': 0, 'time': 0}, 'test_limits': self.test_limits, 'restored': restore,
                          'settings': {'level': level, 'fee': 'normal', 'fiat': 'EUR'}, 'vaults': [], 'bench': None,
                          'signed': {}}
            root = self._root_from_words(words)
            self._derive(root, SIGNER_POOL)
            self.state['fingerprint'] = fingerprint(network, level, self.state['vaults'][0]['address'])
            self.store.write_secret(box)
            self.store.write_state(self.state)
            self.pending_words.clear()
        return self.state

    def export_pack(self, start=0, count=None):
        self._need('signer', 'exporter des adresses')
        vs = self.state['vaults'][int(start):]
        if count is not None:
            vs = vs[:int(count)]
        return self._pack(vs)

    def _pack(self, vaults):
        return {'kind': PACK, 'v': 1, 'network': self.network, 'level': self.state['settings']['level'],
                'fingerprint': self.state['fingerprint'], 'test_limits': self.state['test_limits'],
                'figures': vaults[0]['figures'] if vaults else None,
                'vaults': [{'i': v['i'], 'address': v['address'], 'witness': v['witness']} for v in vaults]}

    def inspect_request(self, req):
        """What the request asks, checked against the phrase's own vaults and the funding transactions' bytes.
        Raises on anything that does not hold."""
        self._need('signer', 'signer une demande')
        st = self.state
        if not isinstance(req, dict) or req.get('kind') != REQUEST or req.get('v') != 1:
            raise self.Error('ce fichier n’est pas une demande de signature Ristretto')
        if req.get('network') != st['network'] or req.get('level') != st['settings']['level']:
            raise self.Error(f'demande pour {req.get("network")}/{req.get("level")}, ce signataire est {st["network"]}/{st["settings"]["level"]}')
        if req.get('fingerprint') != st['fingerprint']:
            raise self.Error('cette demande vient d’un autre wallet (empreinte différente)')
        legs = req.get('legs') or []
        if not 1 <= len(legs) <= MAX_LEGS:
            raise self.Error('nombre de transactions invalide')
        try:
            dest = script_of_address(req['to'], st['network'])
        except Exception:
            raise self.Error('adresse de destination invalide')
        if dest.hex() != req.get('dest_spk'):
            raise self.Error('l’adresse affichée n’est pas celle qui serait payée : demande refusée')
        own = {v['spk']: v['i'] for v in st['vaults']}
        out, seen = [], set()
        for leg in legs:
            kind = leg.get('kind', 'pay')
            i = int(leg['vault'])
            if not 0 <= i < len(st['vaults']) or i in seen:
                raise self.Error(f'coffre {i} inconnu ou demandé deux fois')
            seen.add(i)
            v = st['vaults'][i]
            if leg.get('address') != v['address']:
                raise self.Error(f'le coffre {i} n’a pas cette adresse')
            if dest.hex() in own and kind != 'cpfp':
                raise self.Error('la destination est un coffre de ce wallet')
            if kind == 'cpfp' and own.get(dest.hex()) in (None, i):
                raise self.Error('une accélération doit payer un autre coffre de ce wallet')
            f = leg['funding']
            try:
                ftx = parse_tx(bytes.fromhex(leg['funding_hex']))
            except Exception:
                raise self.Error(f'transaction de financement illisible pour le coffre {i}')
            if ftx.txid() != f['txid']:
                raise self.Error(f'la transaction de financement du coffre {i} n’a pas l’identifiant annoncé')
            vout = int(f['vout'])
            if not 0 <= vout < len(ftx.outputs):
                raise self.Error(f'sortie {vout} absente de la transaction de financement')
            value, spk = ftx.outputs[vout]
            if spk.hex() != v['spk']:
                raise self.Error(f'cette sortie ne paie pas le coffre {i}')
            if value != int(f['amount']):
                raise self.Error(f'montant faux pour le coffre {i} : la transaction dit {value} sats')
            amount, fee, absorbed = int(leg['amount']), int(leg['fee']), int(leg.get('absorbed', 0))
            ch = leg.get('change')
            change = 0
            if ch:
                j = int(ch['i'])
                if not 0 <= j < len(st['vaults']) or j == i or str(j) in st['signed']:
                    raise self.Error('coffre de monnaie invalide')
                if st['vaults'][j]['spk'] != ch.get('spk') or st['vaults'][j]['address'] != ch.get('address'):
                    raise self.Error('la monnaie ne revient pas à un coffre de cette phrase : demande refusée')
                change = int(ch['amount'])
                if change < 546:
                    raise self.Error('monnaie trop petite')
            if amount < dust(dest) or fee < 0 or absorbed < 0 or amount + change + fee + absorbed != value:
                raise self.Error(f'montants incohérents pour le coffre {i}')
            outs = [dest] + ([bytes.fromhex(ch['spk'])] if ch else [])
            vmax = derive.spend_vsize(v['witness'], outs)
            rec = st['signed'].get(str(i))
            already = bool(rec) and rec['hash'] == leg_hash(req, leg)
            if rec and not already:
                raise self.Error(f'le coffre {i} a déjà signé une autre transaction : il ne signera jamais une seconde fois')
            out.append({'vault': i, 'to': req['to'], 'amount': amount, 'fee': fee + absorbed, 'vsize': vmax,
                        'feerate': round((fee + absorbed) / vmax, 2), 'change': change or None,
                        'change_vault': int(ch['i']) if ch else None, 'already': already, 'kind': kind,
                        'funding': value})
        total_fee = sum(x['fee'] for x in out)
        return {'id': req['id'], 'to': req['to'], 'amount': sum(x['amount'] for x in out), 'fee': total_fee,
                'legs': out, 'network': st['network'],
                'warning': 'frais très élevés' if any(x['feerate'] > 200 for x in out) else None}

    def sign_request(self, req, password):
        summary = self.inspect_request(req)
        if not self._sign_lock.acquire(blocking=False):
            raise self.Error('une signature est déjà en cours')
        try:
            root = self._root(password)
        except Exception:
            self._sign_lock.release()
            raise
        plan = {'id': req['id'], 'to': req['to'], 'amount': summary['amount'], 'fee': summary['fee'],
                'feerate': max(x['feerate'] for x in summary['legs']), 'legs': summary['legs']}
        self.job = {'id': req['id'], 'state': 'running', 'plan': plan, 'started': time.time(), 'cancel': False,
                    'legs': [{'step': 'queued', 'tries': 0, 'expected': None, 'rate': None, 'seconds': 0, 'checks': {}}
                             for _ in summary['legs']], 'error': None, 'offline': True}
        self.signed_result = None
        threading.Thread(target=self._run_signer, args=(req, root), daemon=True).start()
        return self.job

    def _run_signer(self, req, root):
        try:
            legs_out = []
            for n, leg in enumerate(req['legs']):
                if self.job['cancel']:
                    raise self.Error('annulé')
                J = self.job['legs'][n]
                i = int(leg['vault'])
                v = self.state['vaults'][i]
                rec = self.state['signed'].get(str(i))
                if rec:                                   # the very same request: the very same transaction
                    J.update(step='sent', txid=rec['txid'], checks=rec['proofs']['checks'])
                    legs_out.append({'vault': i, 'txid': rec['txid'], 'hex': rec['hex'], 'proofs': rec['proofs']})
                    continue
                J['step'] = 'prepare'
                lock = self._lock_of(root, v)
                dest = bytes.fromhex(req['dest_spk'])
                outputs = [(int(leg['amount']), dest)]
                if leg.get('change'):
                    outputs.append((int(leg['change']['amount']), bytes.fromhex(leg['change']['spk'])))
                f = {'txid': leg['funding']['txid'], 'vout': int(leg['funding']['vout']), 'amount': int(leg['funding']['amount'])}
                tx, raw, checks, fig = self._sign_core(v, lock, f, outputs, int(leg['fee']) + int(leg.get('absorbed', 0)), J)
                proofs = {'checks': {k: dict(c) for k, c in checks.items()}, 'figures': fig}
                with self.lock:                           # written before the file exists
                    self.state['signed'][str(i)] = {'txid': tx.txid(), 'hex': raw, 'hash': leg_hash(req, leg),
                                                    'request': req['id'], 'at': int(time.time()), 'proofs': proofs,
                                                    'to': req['to'], 'amount': int(leg['amount'])}
                    v['role'] = v.get('role') or 'spent'
                    if leg.get('change'):
                        self.state['vaults'][int(leg['change']['i'])]['role'] = 'change'
                    self.store.write_state(self.state)
                J.update(step='sent', txid=tx.txid())
                legs_out.append({'vault': i, 'txid': tx.txid(), 'hex': raw, 'proofs': proofs})
            # new addresses for the read-only wallet
            known = int(req.get('known') or 0)
            with self.lock:
                need = known + PACK_TOPUP - len(self.state['vaults'])
                if need > 0:
                    self._derive(root, need)
                self.store.write_state(self.state)
                pack = self._pack(self.state['vaults'][known:known + PACK_TOPUP])
            self.signed_result = {'kind': SIGNED, 'v': 1, 'request': req['id'], 'network': self.network,
                                  'fingerprint': self.state['fingerprint'], 'legs': legs_out, 'pack': pack,
                                  'signed_at': int(time.time())}
            self.job['state'] = 'done'
        except Exception as e:
            self.job['state'] = 'cancelled' if str(e) == 'annulé' else 'error'
            self.job['error'] = str(e)
        finally:
            self.job['finished'] = time.time()
            self._sign_lock.release()

    def signer_overview(self):
        st = self.state
        return {'mode': 'signer', 'network': st['network'], 'level': st['settings']['level'],
                'fingerprint': st['fingerprint'], 'vaults': len(st['vaults']), 'settings': st['settings'],
                'signed': sorted(({'vault': int(i), **{k: r[k] for k in ('txid', 'at', 'to', 'amount', 'request')}}
                                  for i, r in st['signed'].items()), key=lambda x: -x['at']),
                'bench': st.get('bench'), 'solver': self.solver_path and __import__('os').path.basename(self.solver_path),
                'verifier': __import__('os').path.exists(__import__('qsb2.check', fromlist=['VERIFIER']).VERIFIER),
                'test_limits': st['test_limits'], 'balance': None}

    # ================================================================ read-only wallet
    def _check_pack(self, pack):
        if not isinstance(pack, dict) or pack.get('kind') != PACK or pack.get('v') != 1:
            raise self.Error('ce fichier n’est pas un paquet d’adresses Ristretto')
        if pack.get('level') not in p2wsh_pins.LEVELS or not pack.get('vaults'):
            raise self.Error('paquet incomplet')
        for v in pack['vaults']:
            script_of_address(v['address'], pack['network'])     # raises on a bad address
            if not 1000 < int(v['witness']) < 10000:
                raise self.Error('paquet invalide')

    def create_watch(self, pack):
        """A read-only wallet from a signer's pack: no phrase here, ever."""
        self._check_pack(pack)
        st = self.node_status()
        if not st['ok']:
            raise self.Error('nœud Bitcoin injoignable : ' + st['error'])
        if st['chain'] != pack['network']:
            raise self.Error(f'paquet pour {pack["network"]}, nœud sur {st["chain"]}')
        if pack['vaults'][0]['i'] != 0:
            raise self.Error('le premier paquet doit commencer au coffre 0')
        with self.lock:
            if self.store.exists():
                raise self.Error('un wallet existe déjà ici')
            self.node.ensure_watch_wallet()
            net = pack['network']
            h = min(self.MAINNET_BIRTH_HEIGHT, self.node.tip()) if net == 'main' else 0
            birth = {'height': h, 'time': self.node.block_time_at(h) - 7200 if h else 0}
            self.state = {'version': 1, 'mode': 'watch', 'network': net, 'created': int(time.time()), 'birth': birth,
                          'test_limits': bool(pack.get('test_limits')), 'restored': True,
                          'fingerprint': pack['fingerprint'],
                          'settings': {'level': pack['level'], 'fee': 'normal', 'fiat': 'EUR'},
                          'vaults': [], 'bench': None, 'requests': {}}
            if fingerprint(net, pack['level'], pack['vaults'][0]['address']) != pack['fingerprint']:
                raise self.Error('empreinte du paquet incohérente')
            self._merge_pack(pack)
            self.store.write_state(self.state)
            self.restore_job = {'state': 'scanning', 'started': int(time.time()), 'found': 0, 'progress': 0}
        threading.Thread(target=self._watch_rescan, daemon=True).start()
        return self.state

    def _watch_rescan(self):
        try:
            self._watch(self.state['birth']['time'])
            self.sync()
            self.restore_job.update(state='done', finished=int(time.time()), progress=1,
                                    found=sum(1 for v in self.state['vaults'] if v['seen']))
        except Exception as e:
            self.restore_job.update(state='error', error=str(e))

    def _merge_pack(self, pack):
        vs = self.state['vaults']
        if pack['fingerprint'] != self.state['fingerprint'] or pack['network'] != self.network or \
                pack['level'] != self.state['settings']['level']:
            raise self.Error('ce paquet vient d’un autre wallet')
        added = 0
        for p in sorted(pack['vaults'], key=lambda x: x['i']):
            i = int(p['i'])
            if i < len(vs):
                if vs[i]['address'] != p['address']:
                    raise self.Error(f'le coffre {i} du paquet ne correspond pas : refusé')
                continue
            if i != len(vs):
                raise self.Error('paquet avec un trou dans la numérotation')
            vs.append({'i': i, 'level': pack['level'], 'created': int(time.time()), 'role': None, 'seen': False,
                       'watched': False, 'address': p['address'],
                       'spk': script_of_address(p['address'], self.network).hex(), 'witness': int(p['witness']),
                       'figures': pack['figures']})
            added += 1
        return added

    def import_pack(self, pack):
        self._need('watch', 'importer des adresses')
        self._check_pack(pack)
        with self.lock:
            added = self._merge_pack(pack)
            self.store.write_state(self.state)
        self._watch('now')
        return {'added': added, 'fresh': len(self._fresh())}

    def export_request(self, plan_id):
        """The file the signer needs for this plan. Its change vaults are kept for it from now on."""
        self._need('watch', 'préparer une demande')
        plan = self.plans.get(plan_id)
        if not plan or time.time() - plan['created'] > self.PLAN_TTL:
            raise self.Error('ce plan a expiré : refais le récapitulatif')
        with self.lock:
            legs = []
            for leg in plan['legs']:
                v = self.state['vaults'][leg['vault']]
                if leg.get('kind') == 'cpfp':
                    if self.status_of(v) != 'incoming' or v['funding']['txid'] != plan.get('parent'):
                        raise self.Error('la monnaie à accélérer n’est plus disponible')
                    self.state['vaults'][plan['dest_vault']]['role'] = 'cpfp'
                elif self.status_of(v) != 'protected':
                    raise self.Error(f'le coffre {v["i"]} n’est plus disponible')
                f = v['funding']
                raw = (self.txcache.get(f['txid']) or {}).get('hex')
                if not raw:
                    raw = self.node.wallet_tx(f['txid'])['hex']
                ch = None
                if leg['change']:
                    fresh = self._fresh()
                    if not fresh:
                        raise self.Error('plus de coffre libre pour la monnaie : importe un paquet d’adresses')
                    cv = fresh[0]
                    cv['role'] = 'change'
                    ch = {'i': cv['i'], 'address': cv['address'], 'spk': cv['spk'], 'amount': leg['change']}
                legs.append({'vault': v['i'], 'address': v['address'], 'kind': leg.get('kind', 'pay'),
                             'funding': {'txid': f['txid'], 'vout': f['vout'], 'amount': f['amount']},
                             'funding_hex': raw, 'amount': leg['amount'], 'fee': leg['fee'],
                             'absorbed': leg['absorbed'], 'change': ch})
            req = {'kind': REQUEST, 'v': 1, 'id': plan_id, 'network': self.network,
                   'level': self.state['settings']['level'], 'fingerprint': self.state['fingerprint'],
                   'to': plan['to'], 'dest_spk': plan['dest_spk'], 'feerate': plan['feerate'], 'legs': legs,
                   'purpose': plan.get('kind', 'pay'), 'dest_vault': plan.get('dest_vault'), 'parent': plan.get('parent'),
                   'known': len(self.state['vaults']), 'created': int(time.time())}
            self.state['requests'][plan_id] = dict(req, state='waiting')
            for l in legs:            # kept for this request until it comes back signed or is cancelled
                self.state['vaults'][l['vault']]['requested'] = plan_id
            self.store.write_state(self.state)
        self.plans.pop(plan_id, None)
        return req

    def request_file(self, rid):
        """A waiting request, to export again (the signer gives back the same transaction for it)."""
        self._need('watch', 'ré-exporter une demande')
        req = (self.state.get('requests') or {}).get(rid)
        if not req or req.get('state') != 'waiting':
            raise self.Error('aucune demande en attente avec cet identifiant')
        return {k: v for k, v in req.items() if k != 'state'}

    def cancel_request(self, rid):
        """Give up a request the signer never signed: its vaults can be planned again. If the signer did sign it, it
        will refuse any other transaction for those vaults, so nothing is lost by trying."""
        self._need('watch', 'annuler une demande')
        with self.lock:
            req = (self.state.get('requests') or {}).get(rid)
            if not req or req.get('state') != 'waiting':
                raise self.Error('aucune demande en attente avec cet identifiant')
            req['state'] = 'cancelled'
            for l in req['legs']:
                self.state['vaults'][l['vault']].pop('requested', None)
            self.store.write_state(self.state)

    def import_signed(self, signed):
        """Check, test and broadcast what the signer signed. Returns what was broadcast."""
        self._need('watch', 'importer une signature')
        from .engine import verify_spend
        if not isinstance(signed, dict) or signed.get('kind') != SIGNED or signed.get('v') != 1:
            raise self.Error('ce fichier n’est pas une signature Ristretto')
        if signed.get('fingerprint') != self.state['fingerprint'] or signed.get('network') != self.network:
            raise self.Error('cette signature vient d’un autre wallet')
        req = self.state['requests'].get(signed.get('request'))
        if not req:
            raise self.Error('aucune demande en attente ne correspond à ce fichier')
        if len(signed['legs']) != len(req['legs']):
            raise self.Error('nombre de transactions différent de la demande')
        checked = []
        for rl, sl in zip(req['legs'], signed['legs']):
            v = self.state['vaults'][rl['vault']]
            try:
                tx = parse_tx(bytes.fromhex(sl['hex']))
            except Exception:
                raise self.Error('transaction signée illisible')
            want = [(rl['amount'], bytes.fromhex(req['dest_spk']))]
            if rl['change']:
                want.append((rl['change']['amount'], bytes.fromhex(rl['change']['spk'])))
            f = rl['funding']
            if len(tx.inputs) != 1 or (tx.inputs[0].txid, tx.inputs[0].vout) != (f['txid'], f['vout']) or tx.outputs != want:
                raise self.Error(f'la transaction du coffre {rl["vault"]} n’est pas celle demandée : rien n’est diffusé')
            checks = verify_spend(tx, f['amount'], bytes.fromhex(v['spk']))
            if not checks['model']['ok'] or any(checks[k]['ok'] is False for k in checks):
                raise self.Error(f'la signature du coffre {rl["vault"]} ne passe pas les vérifications : rien n’est diffusé')
            if self.network == 'main' and checks['consensus']['ok'] is not True:
                raise self.Error('mainnet : le vérificateur de consensus de Bitcoin Core est obligatoire')
            if rl['fee'] + rl['absorbed'] < tx.vsize():
                raise self.Error('frais sous 1 sat/vB')
            checked.append((rl, sl, tx, checks))
        results = []
        for rl, sl, tx, checks in checked:
            v = self.state['vaults'][rl['vault']]
            with self.lock:                               # the file left the signer: these spends are revealed
                v['spend'] = {'txid': tx.txid(), 'hex': sl['hex'], 'fee': rl['fee'] + rl['absorbed'], 'vsize': tx.vsize(),
                              'to': [] if rl.get('kind') == 'cpfp' else [{'amount': rl['amount'], 'address': req['to']}],
                              'change': {'amount': rl['amount'], 'address': req['to'], 'i': req.get('dest_vault')}
                              if rl.get('kind') == 'cpfp' else
                              ({'amount': rl['change']['amount'], 'address': rl['change']['address'],
                                'i': rl['change']['i']} if rl['change'] else None),
                              'plan': req['id'], 'signed_at': int(signed.get('signed_at') or time.time()),
                              'revealed': True, 'onchain': False, 'offline': True,
                              'proofs': {'checks': checks, 'figures': (sl.get('proofs') or {}).get('figures', {}),
                                         'signer_checks': (sl.get('proofs') or {}).get('checks')}}
                self.store.write_state(self.state)
            acc = self.node.test_accept(sl['hex'])
            checks['node'] = {'ok': bool(acc.get('allowed')), 'detail': acc.get('reject-reason') or 'accepté par le mempool'}
            with self.lock:
                v['spend']['proofs']['checks'] = {k: dict(c) for k, c in checks.items()}
                self.store.write_state(self.state)
            if acc.get('allowed'):
                self.node.broadcast(sl['hex'])
                v['spend']['broadcast_at'] = int(time.time())
            results.append({'vault': rl['vault'], 'txid': tx.txid(), 'broadcast': bool(acc.get('allowed')),
                            'reason': acc.get('reject-reason'), 'checks': checks})
        with self.lock:
            req['state'] = 'done'
            for l in req['legs']:
                self.state['vaults'][l['vault']].pop('requested', None)
            if signed.get('pack'):
                try:
                    self._merge_pack(signed['pack'])
                except Exception:
                    pass
            self.store.write_state(self.state)
        self._watch('now')
        self.sync()
        return {'legs': results, 'fresh': len(self._fresh())}
