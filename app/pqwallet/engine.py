"""The wallet: vaults from the phrase, the chain through the node, sends planned and signed, proofs kept.

Rules that keep coins safe:
  * A vault is spent once. A spend is written to wallet.json before the node sees it. Once it may have left this
    machine (`revealed`), the vault never signs again: it can only broadcast that same transaction once more.
  * Only confirmed coins are signed for: an unconfirmed payment can be replaced, and a spend signed for it would then
    be lost while its openings were shown.
  * A second payment to a vault's address cannot be spent safely (a second spend shows more openings): it is shown as
    locked, never counted as available, and the receive screen hides an address as soon as it is paid.
  * Every spend passes, before it is broadcast: the script model of upstream, Bitcoin Core's consensus library
    (required on mainnet), a check that the same witness fails on a transaction changed by one satoshi, and the
    node's own testmempoolaccept.
"""
import hashlib
import math
import os
import secrets as pysecrets
import threading
import time
import uuid

from . import bip39, derive, vaultcrypt
from .audit import Audit, AuditError
from .offline import OfflineMixin
from .highsec import HighSecMixin, LEGACY_AHEAD
from .notify import Notifier, events_after_sync, check_config, public_view
from .node import RPCError, sats
from .store import Store

from qsb2 import check, model, p2wsh_pins, solver
from qsb2.tx import Tx, Input, script_of_address, dust, SEQ_NO_RELATIVE

POOL_AHEAD = 20                 # fresh vaults kept ready: receive addresses and change, without the password
RESTORE_GAP = 20                # unused vaults in a row that end a restore
PLAN_TTL = 900
MAINNET_BIRTH_HEIGHT = 978_000  # before the first PQSB transaction (block 978,243): a restore rescans from here
LEVELS = sorted(p2wsh_pins.LEVELS)


class WalletError(Exception):
    pass


def pick_solver(directory=None):
    """The solver build for this CPU, chosen when the app starts: an image is built on one machine and runs on
    another, so the build with SHA instructions is used only where this CPU has them (else it would stop at its first
    hash). PQSB_SOLVER names one explicitly."""
    if os.environ.get('PQSB_SOLVER'):
        return os.environ['PQSB_SOLVER']
    d = directory or solver.SOLVER_DIR
    names = []
    if os.environ.get('PQSB_GPU', 'auto') != 'off':
        names.append('search_metal')
        if has_nvidia():                 # the CUDA build only where a card is there: else it stops at its first launch
            names.append('search')
    names += cpu_solvers(d, only_names=True)
    for n in names:
        p = check.binary_in(d, n)
        if p:
            return p
    return None


def has_nvidia():
    import glob
    import shutil
    return bool(glob.glob('/dev/nvidia[0-9]*')) or (shutil.which('nvidia-smi') is not None and os.path.exists('/proc/driver/nvidia'))


def cpu_solvers(directory=None, only_names=False):
    """The CPU builds this machine can run, best first."""
    names = []
    if solver.cpu_has_sha():
        names += ['search_armsha_cpu', 'search_shani_cpu'] if os.uname().machine in ('arm64', 'aarch64') \
            else ['search_shani_cpu']
    names += ['search_cpu']
    if only_names:
        return names
    d = directory or solver.SOLVER_DIR
    return [p for p in (check.binary_in(d, n) for n in names) if p]


def _now():
    return int(time.time())


def verify_spend(tx, amount, spk):
    """The checks of a signed PQSB spend (one input, the vault paying `amount` to scriptPubKey `spk`), from the
    transaction alone: the witness carries the script. Used after signing, and again by a read-only wallet on a
    transaction signed elsewhere."""
    w = tx.inputs[0].witness
    out = {}
    script = w[-1] if w else b''
    if not w or b'\x00\x20' + hashlib.sha256(script).digest() != spk:
        bad = {'ok': False, 'detail': 'le script du témoin n’est pas celui du coffre'}
        return {'model': bad, 'relay': bad, 'consensus': bad, 'tamper': bad}
    ok, why, _ = model.run(script, w[:-1], tx, 0, amount, legacy=False)
    out['model'] = {'ok': ok, 'detail': why}
    relay = model.p2wsh_relay_rules(w)
    out['relay'] = {'ok': not relay, 'detail': ', '.join(relay) or 'toutes respectées'}
    raw = tx.serialize().hex()
    cons = check.consensus_output(raw, spk, amount)
    out['consensus'] = {'ok': cons, 'detail': 'Bitcoin Core libbitcoinconsensus' if cons is not None else 'non installé'}
    bad = Tx(tx.version, tx.locktime)
    i = tx.inputs[0]
    bad.inputs.append(Input(i.txid, i.vout, i.sequence, witness=list(w)))
    bad.outputs = [(tx.outputs[0][0] - 1, tx.outputs[0][1])] + list(tx.outputs[1:])
    bad_ok, bad_why, _ = model.run(script, w[:-1], bad, 0, amount, legacy=False)
    bad_cons = check.consensus_output(bad.serialize().hex(), spk, amount)
    out['tamper'] = {'ok': (not bad_ok) and bad_cons is not True, 'detail': f'1 sat de moins → refusé ({bad_why})'}
    return out


class Wallet(OfflineMixin, HighSecMixin):
    Error = WalletError
    PLAN_TTL = PLAN_TTL
    MAINNET_BIRTH_HEIGHT = MAINNET_BIRTH_HEIGHT

    def __init__(self, folder, node, level=80, test_limits=False, solver_path=None, price=None, min_conf=1):
        self.store = Store(folder)
        self.node = node
        self.level_default = level
        self.test_limits = test_limits
        self.solver_path = solver_path if solver_path is not None else pick_solver()
        self.price = price
        self.min_conf = min_conf
        self.state = self.store.read_state() if self.store.exists() else None
        self.pending_words = {}          # token -> (words, time): a phrase shown, not yet confirmed
        self.plans = {}
        self.job = None
        self.restore_job = None
        self.txcache = {}
        self.chain_info = None
        self.last_sync = 0
        self.sync_error = None
        self.lock = threading.RLock()
        self._sign_lock = threading.Lock()
        self._sync_lock = threading.Lock()      # one sync at a time: the cache of transactions is shared
        self._pw_lock = threading.Lock()        # one password try at a time, a second apart when wrong
        self.store.clean_jobs()                 # solver jobs of a run that stopped hold secrets: never left behind
        self.notifier = Notifier(lambda: ((self.state or {}).get('settings') or {}).get('notify'))

    # ================================================================ setup
    @property
    def network(self):
        return self.state['network'] if self.state else None

    def node_status(self):
        if self.node is None:
            return {'ok': False, 'offline': True, 'error': 'signataire hors ligne : aucun nœud', 'chain': None}
        try:
            chain, info = self.node.chain()
            self.chain_info = {'chain': chain, 'blocks': info['blocks'], 'headers': info['headers'],
                               'progress': float(info.get('verificationprogress', 0)),
                               'ibd': bool(info.get('initialblockdownload')), 'pruned': bool(info.get('pruned'))}
            return {'ok': True, **self.chain_info}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def new_words(self):
        words = bip39.generate(24)
        token = pysecrets.token_hex(16)
        self.pending_words = {token: (words, time.time())}
        return token, words

    def create(self, password, words=None, token=None, restore=False, level=None):
        """A new wallet from the words just shown (token), or a restore from words typed in. The level is fixed for
        the wallet: a restore must use the level the wallet was made with (80 unless changed)."""
        level = int(level or self.level_default)
        if level not in LEVELS:
            raise WalletError('niveau inconnu')
        with self.lock:
            if self.store.exists():
                raise WalletError('un wallet existe déjà ici')
            words = self._checked_words(words, token, restore)
            st = self.node_status()
            if not st['ok']:
                raise WalletError('nœud Bitcoin injoignable : ' + st['error'])
            network = st['chain']
            if self.test_limits and network == 'main':
                raise WalletError('les limites de test ne sont jamais utilisées sur mainnet')
            box = vaultcrypt.seal({'words': words}, password)
            self.node.ensure_watch_wallet()     # every call that can fail comes before the first file is written
            tip = self.node.tip()
            if restore:
                h = min(MAINNET_BIRTH_HEIGHT, tip) if network == 'main' else 0
                birth = {'height': h, 'time': self.node.block_time_at(h) - 7200 if h else 0}
            else:
                birth = {'height': tip, 'time': 'now'}
            self.state = {
                'version': 1, 'network': network, 'created': _now(), 'birth': birth,
                'test_limits': self.test_limits, 'restored': restore,
                'settings': {'level': level, 'fee': 'normal', 'fiat': 'EUR'},
                'vaults': [], 'bench': None,
            }
            root = self._root_from_words(words)
            if restore:
                # the node rescans the chain from the birth: that runs in the background
                self._derive(root, POOL_AHEAD * 2)
                self.restore_job = {'state': 'scanning', 'started': _now(), 'found': 0, 'progress': 0}
            else:
                self._derive(root, POOL_AHEAD)
                self._legacy_derive(root, LEGACY_AHEAD)
                todo = [(v['address'], f'pqsb-{v["i"]}') for v in self.state['vaults']]
                try:
                    self.node.import_addresses(todo, 'now')
                    self.node.import_scripts([(L['script'], f'pqsb-124-{L["i"]}') for L in self.state['legacy']], 'now')
                except Exception:
                    self.state = None
                    raise
                for v in self.state['vaults'] + self.state['legacy']:
                    v['watched'] = True
            self.store.write_secret(box)
            self.store.write_state(self.state)
            self.pending_words.clear()
        if restore:
            threading.Thread(target=self._restore, args=(root,), daemon=True).start()
        else:
            self.sync()
        return self.state

    def _checked_words(self, words, token, restore):
        """The words of a new wallet (the phrase shown, by its token) or of a restore (typed in), checked."""
        if not restore:
            got = self.pending_words.get(token)
            if not got or time.time() - got[1] > 3600:
                raise WalletError('phrase expirée : recommence la création')
            if words is not None and bip39.normalize(words) != bip39.normalize(got[0]):
                raise WalletError('les mots ne correspondent pas à la phrase affichée')
            words = got[0]
        try:
            bip39.to_entropy(words or '')
        except bip39.InvalidMnemonic as e:
            raise WalletError(str(e))
        words = ' '.join(bip39.normalize(words))
        if len(words.split()) != 24 and not restore:
            raise WalletError('24 mots attendus')
        return words

    def _root_from_words(self, words):
        return derive.root_key(bip39.to_seed(words))

    def _words(self, password):
        if self.mode == 'watch':
            raise WalletError('wallet en lecture seule : la phrase secrète est sur le signataire hors ligne')
        with self._pw_lock:
            try:
                return vaultcrypt.open_sealed(self.store.read_secret(), str(password or ''))['words']
            except vaultcrypt.BadPassword:
                time.sleep(1.0)
                raise WalletError('mot de passe incorrect')

    def _root(self, password):
        return self._root_from_words(self._words(password))

    def reveal_words(self, password):
        return self._words(password)

    def more_addresses(self, password):
        """More fresh vaults (the ready ones are derived from the phrase, so this needs the password)."""
        if self.mode == 'watch':
            raise WalletError('lecture seule : importe un paquet d’adresses depuis le signataire')
        self._topup(self._root(password), POOL_AHEAD)
        return len(self._fresh())

    def check_password(self, password):
        self._root(password)
        return True

    # ================================================================ vaults
    def _lock_of(self, root, v):
        lock = derive.derive_lock(root, self.network, v['level'], v['i'], test=self.state['test_limits'])
        if lock.script.hex() != v['script']:
            raise WalletError(f'le coffre {v["i"]} ne correspond pas à cette phrase')
        return lock

    def _fresh(self):
        return [v for v in self.state['vaults'] if not v.get('role') and not v.get('seen')]

    def _derive(self, root, count):
        """`count` more vaults at the wallet's level, not yet watched by the node."""
        level = self.state['settings']['level']
        new = []
        for _ in range(count):
            i = len(self.state['vaults'])
            lock = derive.derive_lock(root, self.network, level, i, test=self.state['test_limits'])
            v = {'i': i, 'level': level, 'created': _now(), 'role': None, 'seen': False, 'watched': False,
                 **derive.public_info(lock, self.network)}
            self.state['vaults'].append(v)
            new.append(v)
        return new

    def _watch(self, timestamp):
        """The node watches every vault not watched yet (a timestamp in the past rescans from it)."""
        with self.lock:
            todo = [v for v in self.state['vaults'] if not v.get('watched')]
        if todo:       # outside the lock: a rescan can take minutes, the interface keeps answering
            self.node.import_addresses([(v['address'], f'pqsb-{v["i"]}') for v in todo], timestamp)
            with self.lock:
                for v in todo:
                    v['watched'] = True
                self.store.write_state(self.state)
        return todo

    def _topup(self, root, ahead=POOL_AHEAD, timestamp='now'):
        """Derive vaults until `ahead` of them are fresh; the node watches each new address."""
        with self.lock:
            need = ahead - len(self._fresh())
            new = self._derive(root, need) if need > 0 else []
        self._watch(timestamp)
        return new

    def receive_address(self, fresh=False):
        """The address to give a payer: the oldest vault shown for receiving and not paid yet, else the next fresh one."""
        with self.lock:
            vs = self.state['vaults']
            cur = [v for v in vs if v.get('role') == 'receive' and not v.get('seen') and not v.get('skipped')]
            if cur and fresh:
                for v in cur:
                    v['skipped'] = True
                cur = []
            if not cur:
                f = self._fresh()
                if not f:
                    return None
                f[0]['role'] = 'receive'
                f[0]['shown_at'] = _now()
                self.store.write_state(self.state)
                cur = [f[0]]
            v = cur[0]
            return {'i': v['i'], 'address': v['address'], 'level': v['level'], 'figures': v['figures'],
                    'fresh_left': len(self._fresh())}

    # ================================================================ chain
    def sync(self):
        """Reads the node's watch-only wallet and rebuilds, for every vault, its funding, extra payments and spend."""
        if not self.state or self.node is None or self.mode == 'signer':
            return
        with self._sync_lock:
            self._sync()

    def _sync(self):
        try:
            self.node_status()
            entries = self.node.transactions(100000)
            confs, height, btime = {}, {}, {}
            for e in entries:
                c = int(e.get('confirmations', 0))
                if c < 0 or e.get('abandoned'):
                    continue
                confs[e['txid']] = c
                height[e['txid']] = e.get('blockheight')
                btime[e['txid']] = e.get('blocktime') or e.get('time')
            # a transaction whose outputs are all this wallet's and that no address names (a whole deposit into a
            # high-security vault) is "change" to Bitcoin Core: listtransactions leaves it out. Asked by its txid.
            for txid in self._own_txids():
                if txid in confs:
                    continue
                try:
                    t = self.node.wallet_tx(txid)
                except RPCError:
                    continue
                c = int(t.get('confirmations', 0))
                if c < 0 or t.get('abandoned'):
                    continue
                confs[txid], height[txid] = c, t.get('blockheight')
                btime[txid] = t.get('blocktime') or t.get('time')
            for txid in confs:
                if txid not in self.txcache:
                    t = self.node.wallet_tx(txid)
                    d = t['decoded']
                    self.txcache[txid] = {
                        'vin': [(i.get('txid'), i.get('vout')) for i in d['vin']],
                        'vout': [(sats(o['value']), o['scriptPubKey'].get('address'), o['scriptPubKey']['hex']) for o in d['vout']],
                        'time': t.get('time'), 'hex': t.get('hex'),
                    }
            with self.lock:
                self._apply(confs, height, btime)
                events = events_after_sync(self)
                self.store.write_state(self.state)
            for e in events:
                self.notify(*e)
            self.sync_error = None
        except (ConnectionError, RPCError, OSError) as e:
            self.sync_error = str(e)
        self.last_sync = _now()

    def _own_txids(self):
        with self.lock:
            out = {(v.get('spend') or {}).get('txid') for v in self.state['vaults']}
            for L in self.state.get('legacy') or []:
                out.add((L.get('pending') or {}).get('txid'))
                out.add((L.get('spend') or {}).get('txid'))
        out.discard(None)
        return out

    def _apply(self, confs, height, btime):
        by_addr = {v['address']: v for v in self.state['vaults']}
        outs = {}                                   # address -> [output]
        spent_by = {}                               # (txid, vout) -> spending txid
        for txid, t in self.txcache.items():
            if txid not in confs:
                continue
            for n, (amount, addr, spk) in enumerate(t['vout']):
                if addr in by_addr:
                    outs.setdefault(addr, []).append({'txid': txid, 'vout': n, 'amount': amount, 'confs': confs[txid],
                                                      'height': height.get(txid), 'time': btime.get(txid) or t['time']})
            for prev in t['vin']:
                if prev[0]:
                    spent_by[prev] = txid
        ours = set(by_addr)
        for v in self.state['vaults']:
            os_ = sorted(outs.get(v['address'], []), key=lambda o: (o['height'] or 1 << 40, o['txid'], o['vout']))
            v['seen'] = bool(os_)
            if not os_:
                v['funding'], v['extra'] = None, []
                continue
            spent = [o for o in os_ if (o['txid'], o['vout']) in spent_by]
            old = v.get('funding')
            if spent:
                fund = spent[0]
            elif old and any((o['txid'], o['vout']) == (old['txid'], old['vout']) for o in os_):
                fund = next(o for o in os_ if (o['txid'], o['vout']) == (old['txid'], old['vout']))
            else:
                fund = max(os_, key=lambda o: o['amount'])
            v['funding'] = fund
            v['extra'] = [dict(o, spent=(o['txid'], o['vout']) in spent_by) for o in os_ if o is not fund]
            sp = spent_by.get((fund['txid'], fund['vout']))
            rec = v.get('spend') or {}
            if sp:
                t = self.txcache[sp]
                lspk = {L['script']: L['i'] for L in self.state.get('legacy') or []}
                dests = [{'amount': a, 'address': ad, **({'legacy': lspk[spk]} if spk in lspk else {})}
                         for a, ad, spk in t['vout'] if ad not in ours]
                change = [{'amount': a, 'address': ad, 'i': by_addr[ad]['i']} for a, ad, _ in t['vout'] if ad in ours]
                rec.update({'txid': sp, 'confs': confs[sp], 'height': height.get(sp), 'time': btime.get(sp) or t['time'],
                            'onchain': True, 'revealed': True, 'to': dests, 'change': change[0] if change else None,
                            'fee': fund['amount'] - sum(a for a, _, _ in t['vout'])})
                if rec.get('hex') is None:
                    rec['hex'] = t['hex']
                v['spend'] = rec
                for c in change:
                    by_addr[c['address']]['role'] = by_addr[c['address']].get('role') or 'change'
            elif rec:
                rec['onchain'] = False
                v['spend'] = rec
        self._legacy_apply(confs, height, btime)

    def status_of(self, v):
        f, s = v.get('funding'), v.get('spend')
        if not f:
            return 'waiting' if v.get('role') == 'receive' and not v.get('skipped') else 'fresh'
        if s and s.get('onchain'):
            return 'spent' if s['confs'] > 0 else 'spending'
        if s and s.get('hex'):
            return 'signed'
        if v.get('requested'):
            return 'requested'
        return 'protected' if f['confs'] >= self.min_conf else 'incoming'

    @staticmethod
    def too_small(v):
        """A vault whose coins cannot pay even 1 sat/vB of its own spend and an output: they are stuck."""
        f = v.get('funding')
        return bool(f) and f['amount'] < derive.spend_vsize(v['witness'], [b'\x00\x14' + bytes(20)]) + 294

    def spendable(self):
        return [v for v in self.state['vaults'] if self.status_of(v) == 'protected' and not self.too_small(v)]

    def overview(self):
        if self.mode == 'signer':
            return self.signer_overview()
        with self.lock:
            st = self.state
            available = incoming = locked = small = 0
            vaults = []
            for v in st['vaults']:
                s = self.status_of(v)
                f = v.get('funding')
                if s == 'requested':
                    available += f['amount']
                elif s == 'protected' and self.too_small(v):
                    small += f['amount']
                elif s == 'protected':
                    available += f['amount']
                elif s == 'incoming':
                    incoming += f['amount']
                for e in v.get('extra', []):
                    if not e['spent']:
                        locked += e['amount']
                if s != 'fresh':            # unused vaults (skipped addresses, the ready pool) are not listed
                    vaults.append(self._vault_view(v, s))
            price = self.price.get(st['settings']['fiat']) if self.price else None
            hs = self.legacy_balance()
            return {
                'network': st['network'], 'level': st['settings']['level'], 'settings': st['settings'],
                'test_limits': st['test_limits'],
                'balance': {'available': available, 'incoming': incoming, 'locked': locked, 'small': small,
                            'vault124': hs['safe'], 'vault124_incoming': hs['incoming'],
                            'total': available + incoming + small + hs['safe'] + hs['incoming']},
                'legacy_enabled': bool(st.get('legacy')),
                'price': price, 'vaults': vaults, 'history': self.history(),
                'fresh_left': len(self._fresh()), 'node': self.chain_info, 'sync_error': self.sync_error,
                'last_sync': self.last_sync, 'restore': self.restore_job, 'bench': st.get('bench'),
                'solver': os.path.basename(self.solver_path) if self.solver_path else None,
                'verifier': os.path.exists(check.VERIFIER),
                'mode': self.mode, 'fingerprint': st.get('fingerprint'),
                'notify': {**public_view(st['settings'].get('notify')), 'last': self.notifier.last},
                'requests': [r for r in (st.get('requests') or {}).values() if r.get('state') == 'waiting'],
            }

    def _vault_view(self, v, s=None):
        s = s or self.status_of(v)
        out = {k: v.get(k) for k in ('i', 'level', 'address', 'role', 'figures', 'funding', 'extra', 'created', 'skipped')}
        out['status'] = s
        out['too_small'] = self.too_small(v)
        if v.get('spend'):
            out['spend'] = {k: v['spend'].get(k) for k in ('txid', 'confs', 'height', 'time', 'to', 'change', 'fee', 'vsize',
                                                           'proofs', 'onchain', 'revealed', 'plan', 'signed_at')}
        return out

    def vault(self, i):
        with self.lock:
            v = self._vault_at(i)
            out = self._vault_view(v)
            out['script'] = v.get('script')
            out['spk'] = v['spk']
            return out

    def history(self):
        """Receives and sends, newest first. A send's change is part of it, not a receive."""
        items, spends = [], {}
        for v in self.state['vaults']:
            s = v.get('spend')
            if s and s.get('txid'):
                spends[s['txid']] = v
        for L in self.state.get('legacy') or []:
            s = L.get('spend')
            if s and s.get('txid'):
                spends[s['txid']] = L
                if s.get('onchain') or s.get('revealed'):
                    back = [d for d in s.get('to') or [] if d.get('i') is not None]
                    items.append({'kind': 'withdraw124', 'txid': s['txid'], 'amount': sum(d['amount'] for d in s.get('to') or []),
                                  'to': [d['address'] for d in s.get('to') or []], 'fee': s.get('fee'), 'back': bool(back),
                                  'confs': s.get('confs', 0) if s.get('onchain') else 0, 'onchain': s.get('onchain'),
                                  'time': s.get('time') or s.get('signed_at'), 'legacy': L['i'], 'proofs': bool(s.get('proofs'))})
        for v in self.state['vaults']:
            f = v.get('funding')
            for o in ([f] if f else []) + list(v.get('extra', [])):
                if o['txid'] in spends:
                    continue            # change of our own send
                items.append({'kind': 'receive', 'txid': o['txid'], 'amount': o['amount'], 'confs': o['confs'],
                              'time': o['time'], 'vault': v['i'], 'locked': o is not f})
            s = v.get('spend')
            if s and s.get('txid') and (s.get('onchain') or s.get('revealed')) and not (s.get('to') or []) and s.get('change'):
                items.append({'kind': 'bump', 'txid': s['txid'], 'amount': 0, 'to': [], 'fee': s.get('fee'),
                              'confs': s.get('confs', 0) if s.get('onchain') else 0, 'onchain': s.get('onchain'),
                              'time': s.get('time') or s.get('signed_at'), 'vault': v['i'], 'change': s.get('change'),
                              'plan': s.get('plan'), 'proofs': bool(s.get('proofs'))})
            elif s and s.get('txid') and (s.get('onchain') or s.get('revealed')) and (
                    s.get('legacy') is not None or any(d.get('legacy') is not None for d in s.get('to') or [])):
                li = s.get('legacy')
                if li is None:
                    li = next(d['legacy'] for d in s['to'] if d.get('legacy') is not None)
                items.append({'kind': 'deposit124', 'txid': s['txid'], 'to': [], 'legacy': li,
                              'amount': sum(d['amount'] for d in s.get('to') or [] if d.get('legacy') is not None),
                              'fee': s.get('fee'), 'confs': s.get('confs', 0) if s.get('onchain') else 0,
                              'onchain': s.get('onchain'), 'time': s.get('time') or s.get('signed_at'), 'vault': v['i'],
                              'change': s.get('change'), 'plan': s.get('plan'), 'proofs': bool(s.get('proofs'))})
            elif s and s.get('txid') and (s.get('onchain') or s.get('revealed')):
                items.append({'kind': 'send', 'txid': s['txid'], 'amount': sum(d['amount'] for d in s.get('to') or []),
                              'to': [d['address'] for d in s.get('to') or []], 'fee': s.get('fee'),
                              'confs': s.get('confs', 0) if s.get('onchain') else 0, 'onchain': s.get('onchain'),
                              'time': s.get('time') or s.get('signed_at'), 'vault': v['i'],
                              'change': s.get('change'), 'plan': s.get('plan'), 'proofs': bool(s.get('proofs'))})
        items.sort(key=lambda x: (x['confs'] == 0, x['time'] or 0), reverse=True)
        return items

    # ================================================================ restore
    def _restore(self, root):
        """Rescans from the wallet's birth: the vaults of the phrase, in order, until RESTORE_GAP in a row were never
        paid. A vault found spent on chain is known spent: it never signs again."""
        try:
            stop = threading.Event()

            def progress():
                while not stop.is_set():
                    try:
                        s = self.node.scanning()
                        if s:
                            self.restore_job['progress'] = float(s.get('progress', 0))
                    except Exception:
                        pass
                    stop.wait(1)
            threading.Thread(target=progress, daemon=True).start()
            while True:
                self._watch(self.state['birth']['time'])     # returns when the node has rescanned
                self.sync()
                used = [v['i'] for v in self.state['vaults'] if v['seen']]
                top = max(used) if used else -1
                self.restore_job['found'] = len(used)
                need = top + 1 + RESTORE_GAP - len(self.state['vaults'])
                if need <= 0:
                    break
                with self.lock:
                    self._derive(root, need)
            stop.set()
            self._topup(root)
            self._legacy_restore(root)
            self._legacy_topup(root)
            self.sync()
            self.restore_job.update(state='done', finished=_now(), progress=1)
        except Exception as e:
            self.restore_job.update(state='error', error=str(e))

    # ================================================================ fees and plans
    def feerates(self):
        r = self.node.feerates()
        if self.network != 'main':
            r = {k: (x or {'rapide': 5.0, 'normal': 3.0, 'eco': 2.0}[k]) for k, x in r.items()}
        return r

    def plan(self, to, amount=None, feerate=None, send_all=False):
        """How a payment is made: one transaction per vault used ("leg"), each paying `to`; the last one sends its
        change to a fresh vault."""
        with self.lock:
            if self.job and self.job['state'] in ('running',):
                raise WalletError('une signature est déjà en cours')
            to = to.strip()
            try:
                dest = script_of_address(to, self.network)
            except (ValueError, IndexError) as e:
                raise WalletError(f'adresse invalide pour {self.network} : {e}')
            if any(v['spk'] == dest.hex() for v in self.state['vaults']):
                raise WalletError("c'est une adresse de ce wallet : utilise une adresse externe")
            if self.network == 'main' and not os.path.exists(check.VERIFIER):
                raise WalletError('mainnet : le vérificateur de consensus de Bitcoin Core est absent de cette installation')
            if feerate is None:
                feerate = self.feerates().get(self.state['settings']['fee'])
            if feerate is None:
                # a PQSB spend cannot be bumped later: never guess a fee on mainnet
                if self.network == 'main':
                    raise WalletError('ton nœud n’a pas encore d’estimation de frais : réessaie dans quelques minutes')
                feerate = 2.0
            feerate = float(feerate)
            if not 1.0 <= feerate <= 1000:
                raise WalletError('frais entre 1 et 1000 sat/vB')
            coins = sorted(self.spendable(), key=lambda v: v['funding']['amount'])
            if not coins:
                raise WalletError('aucun coffre confirmé à dépenser')
            fresh = self._fresh()
            change_spk = bytes.fromhex(fresh[0]['spk']) if fresh else b'\x00\x20' + bytes(32)
            min_out = dust(dest)

            def fee_for(v, with_change):
                outs = [dest] + ([change_spk] if with_change else [])
                vs = derive.spend_vsize(v['witness'], outs)
                return math.ceil(vs * feerate), vs

            legs = []
            if send_all:
                for v in coins:
                    fee, vs = fee_for(v, False)
                    if v['funding']['amount'] - fee >= min_out:
                        legs.append({'vault': v['i'], 'amount': v['funding']['amount'] - fee, 'fee': fee, 'vsize': vs,
                                     'change': None, 'absorbed': 0})
                if not legs:
                    raise WalletError('les frais dépassent le contenu des coffres')
            else:
                amount = int(amount or 0)
                if amount < min_out:
                    raise WalletError(f'montant minimum : {min_out} sats')
                legs = self._choose(coins, amount, fee_for, feerate, min_out)
            total_fee = sum(l['fee'] + l['absorbed'] for l in legs)
            pid = uuid.uuid4().hex[:12]
            bench = self.state.get('bench') or {}
            rate = bench.get('rate')
            expected = [2 ** self.state['vaults'][l['vault']]['figures']['signer_log2'] for l in legs]
            plan = {'id': pid, 'to': to, 'dest_spk': dest.hex(), 'feerate': feerate, 'legs': legs,
                    'amount': sum(l['amount'] for l in legs), 'fee': total_fee, 'created': time.time(),
                    'expected_tries': sum(expected), 'eta': (sum(expected) / rate) if rate else None}
            self.plans = {k: p for k, p in self.plans.items() if time.time() - p['created'] < PLAN_TTL}
            self.plans[pid] = plan
            return plan

    def bump_options(self, i):
        """Can the unconfirmed send of vault `i` be sped up, and from what. Its change, still unconfirmed, is spent
        to a fresh vault with enough fee for parent and child together (CPFP). Safe although unconfirmed: only this
        wallet could replace its own PQSB transaction, and it never signs twice."""
        v = self._vault_at(i)
        s = v.get('spend')
        if not s or not s.get('onchain') or s.get('confs', 0) > 0:
            raise WalletError('seul un envoi en attente de confirmation peut être accéléré')
        ch = s.get('change')
        if not ch:
            raise WalletError('cet envoi n’a pas de monnaie : il ne peut pas être accéléré d’ici (le destinataire, lui, peut le faire)')
        c = self._vault_at(ch['i'])
        if self.status_of(c) != 'incoming' or c['funding']['txid'] != s['txid']:
            raise WalletError('la monnaie de cet envoi n’est plus disponible')
        return v, s, c

    def plan_bump(self, i, feerate):
        with self.lock:
            v, s, c = self.bump_options(i)
            fresh = [x for x in self._fresh() if x['i'] != c['i']]
            if not fresh:
                raise WalletError('plus de coffre libre')
            dest = fresh[0]
            feerate = float(feerate)
            if not 1 <= feerate <= 1000:
                raise WalletError('frais entre 1 et 1000 sat/vB')
            child_vs = derive.spend_vsize(c['witness'], [bytes.fromhex(dest['spk'])])
            parent_vs, parent_fee = int(s.get('vsize') or 0), int(s.get('fee') or 0)
            if not parent_vs:
                parent_vs = self.node.call('getmempoolentry', s['txid'])['vsize']
            fee = max(math.ceil(feerate * (parent_vs + child_vs)) - parent_fee, child_vs)
            amount = c['funding']['amount'] - fee
            if amount < 546:
                raise WalletError(f'la monnaie ({c["funding"]["amount"]} sats) ne couvre pas {fee} sats de frais')
            pid = uuid.uuid4().hex[:12]
            rate = self.state.get('bench') and self.state['bench'].get('rate')
            plan = {'id': pid, 'kind': 'cpfp', 'parent': s['txid'], 'to': dest['address'], 'dest_spk': dest['spk'],
                    'dest_vault': dest['i'], 'feerate': feerate, 'amount': amount, 'fee': fee, 'created': time.time(),
                    'package_rate': round((parent_fee + fee) / (parent_vs + child_vs), 2),
                    'legs': [{'vault': c['i'], 'amount': amount, 'fee': fee, 'vsize': child_vs, 'change': None,
                              'absorbed': 0, 'kind': 'cpfp'}],
                    'expected_tries': 2 ** c['figures']['signer_log2']}
            plan['eta'] = plan['expected_tries'] / rate if rate else None
            self.plans[pid] = plan
            return plan

    def _choose(self, coins, amount, fee_for, feerate, min_out):
        def leg(v, pay):
            have = v['funding']['amount']
            fee0, vs0 = fee_for(v, False)
            if have - fee0 < pay:
                return None
            rest = have - fee0 - pay
            if rest == 0:
                return {'vault': v['i'], 'amount': pay, 'fee': fee0, 'vsize': vs0, 'change': None, 'absorbed': 0}
            fee1, vs1 = fee_for(v, True)
            change = have - fee1 - pay
            # a change worth less than what spending it later would cost is added to the fee, never kept
            floor = max(546, math.ceil(feerate * 1100))
            if change >= floor:
                return {'vault': v['i'], 'amount': pay, 'fee': fee1, 'vsize': vs1, 'change': change, 'absorbed': 0}
            return {'vault': v['i'], 'amount': pay, 'fee': fee0, 'vsize': vs0, 'change': None, 'absorbed': rest}

        # one vault: the smallest that covers it
        for v in coins:
            l = leg(v, amount)
            if l:
                return [l]
        # several: the largest vaults whole, then the smallest that covers the rest
        legs, left = [], amount
        pool = sorted(coins, key=lambda v: -v['funding']['amount'])
        while pool:
            for v in sorted(pool, key=lambda v: v['funding']['amount']):
                l = leg(v, left)
                if l:
                    return legs + [l]
            v = pool.pop(0)
            fee, vs = fee_for(v, False)
            part = v['funding']['amount'] - fee
            if part < min_out:
                break
            if left - part < min_out and left - part != 0:
                part = left - min_out
                l = leg(v, part)
                if not l:
                    break
                legs.append(l)
                left -= part
                continue
            legs.append({'vault': v['i'], 'amount': part, 'fee': fee, 'vsize': vs, 'change': None, 'absorbed': 0})
            left -= part
            if left == 0:
                return legs
        raise WalletError('solde disponible insuffisant (frais compris)')

    # ================================================================ signing
    def benchmark(self, seconds_hint=True):
        """The solver's rate on this machine, from a short real search on a throwaway lock."""
        if not self.solver_path:
            return None
        if self.job and self.job['state'] == 'running':
            raise WalletError('une signature est en cours : mesure plus tard')
        import tempfile
        lock = p2wsh_pins.PinLock.level(80)
        tx = Tx(2, 0)
        tx.inputs.append(Input('11' * 32, 0))
        tx.outputs.append((90_000, b'\x00\x14' + bytes(20)))
        d = tempfile.mkdtemp(prefix='pqsb-bench-')
        tok = solver._job_dir.set(d)
        try:
            count = 1 << 25 if solver.is_cpu(self.solver_path) else 1 << 28
            t = time.time()
            lines = solver._run(self.solver_path, [solver.job(lock, tx, 100_000, count=count)], ['--max-hits', 1],
                                cpu_batch=1 << 20)
            done = [dict(w.split('=') for w in l[1:]) for l in lines if l and l[0] == 'DONE']
            secs = sum(float(x['seconds']) for x in done) or (time.time() - t)
            tried = sum(int(x['searched']) for x in done)
        finally:
            solver._job_dir.reset(tok)
            try:
                os.rmdir(d)
            except OSError:
                pass
        bench = {'rate': tried / secs, 'solver': os.path.basename(self.solver_path), 'at': _now(),
                 'cpus': os.cpu_count()}
        with self.lock:
            self.state['bench'] = bench
            self.store.write_state(self.state)
        return bench

    def execute(self, plan_id, password):
        if self.mode != 'hot':
            raise WalletError('lecture seule : exporte la demande de signature pour le signataire hors ligne')
        plan = self.plans.get(plan_id)
        if not plan or time.time() - plan['created'] > PLAN_TTL:
            raise WalletError('ce plan a expiré : refais le récapitulatif')
        if not self._sign_lock.acquire(blocking=False):
            raise WalletError('une signature est déjà en cours')
        try:
            root = self._root(password)
        except Exception:
            self._sign_lock.release()
            raise
        self.job = {'id': plan_id, 'state': 'running', 'plan': plan, 'started': time.time(), 'cancel': False,
                    'legs': [{'step': 'queued', 'tries': 0, 'expected': None, 'rate': None, 'seconds': 0,
                              'checks': {}} for _ in plan['legs']], 'error': None}
        self.plans.pop(plan_id, None)
        threading.Thread(target=self._run_plan, args=(plan, root), daemon=True).start()
        return self.job

    def cancel(self):
        if self.job and self.job['state'] == 'running':
            self.job['cancel'] = True
        return self.job

    def job_view(self):
        if not self.job:
            return None
        j = {k: v for k, v in self.job.items() if k != 'plan'}
        j['plan'] = {k: self.job['plan'].get(k) for k in ('id', 'to', 'amount', 'fee', 'feerate', 'legs', 'kind', 'package_rate', 'legacy',
                                                       'service')}
        return j

    def notify(self, event, title, text, amount=None):
        try:
            return self.notifier.send(event, title, text, amount)
        except Exception:
            return None

    def set_notify(self, cfg):
        try:
            c = check_config(cfg or {}, (self.state['settings'].get('notify') or {}))
        except ValueError as e:
            raise WalletError(str(e))
        with self.lock:
            self.state['settings']['notify'] = c
            self.store.write_state(self.state)
        return c

    def test_notify(self):
        if not self.notifier.enabled():
            raise WalletError('aucune notification configurée')
        c = self.state['settings']['notify']
        self.notifier.send(next((e for e, on in c['events'].items() if on), 'receive'), 'Ristretto',
                           'Notification de test : tout fonctionne', wait=True)
        return self.notifier.last[:2]

    def _run_plan(self, plan, root):
        try:
            self._topup(root)
            if plan.get('kind') == 'legacy-spend':
                self._run_legacy_spend(plan, root)
            else:
                for n, leg in enumerate(plan['legs']):
                    if self.job['cancel']:
                        raise WalletError('annulé')
                    self._run_leg(plan, n, leg, root)
            if plan.get('kind') == 'legacy-fund':
                self._legacy_topup(root)
            self.job['state'] = 'done'
        except Exception as e:
            self.job['state'] = 'error' if str(e) != 'annulé' else 'cancelled'
            self.job['error'] = str(e)
        finally:
            self.job['finished'] = time.time()
            del root
            self._sign_lock.release()
            if self.job['state'] == 'done' and plan.get('kind') in ('legacy-fund', 'legacy-spend'):
                self.notify('signing', 'Dépôt 124 bits remis au mineur' if plan['kind'] == 'legacy-fund' else
                            'Retrait 124 bits remis au mineur', 'En attente d’un bloc du mineur', plan.get('amount'))
            elif self.job['state'] == 'done':
                self.notify('signing', 'Envoi signé et diffusé', f'{len(plan["legs"])} transaction(s)',
                            plan.get('amount') if plan.get('kind') != 'cpfp' else None)
            else:
                self.notify('signing', 'Signature arrêtée', self.job.get('error') or '')
            try:
                self.sync()
            except Exception:
                pass

    def _run_leg(self, plan, n, leg, root):
        J = self.job['legs'][n]
        J['step'] = 'prepare'
        fund124 = plan.get('kind') == 'legacy-fund'
        with self.lock:
            v = self.state['vaults'][leg['vault']]
            cpfp = leg.get('kind') == 'cpfp'
            if fund124:
                L = self._legacy_at(plan['legacy'])
                if L['script'] != plan['dest_spk'] or L.get('funding') or L.get('pending') or L.get('extra'):
                    raise WalletError('ce coffre 124 bits a déjà reçu un dépôt : un coffre ne se paie qu’une fois')
            if cpfp:
                if self.status_of(v) != 'incoming' or v['funding']['txid'] != plan.get('parent'):
                    raise WalletError('la monnaie à accélérer n’est plus disponible')
                self.state['vaults'][plan['dest_vault']]['role'] = 'cpfp'
            elif self.status_of(v) != 'protected':
                raise WalletError(f'le coffre {v["i"]} n\'est plus disponible ({self.status_of(v)})')
            rec = v.get('spend')
            if rec and rec.get('revealed'):
                raise WalletError(f'le coffre {v["i"]} a déjà une dépense publiée : il ne signera jamais une seconde fois')
            f = v['funding']
            change_v = None
            if leg['change']:
                fresh = self._fresh()
                if not fresh:
                    raise WalletError('plus de coffre libre pour la monnaie')
                change_v = fresh[0]
                change_v['role'] = 'change'
                self.store.write_state(self.state)
        out = self.node.txout(f['txid'], f['vout'], True)
        if not out or (int(out.get('confirmations', 0)) < self.min_conf and not cpfp):
            raise WalletError(f'le paiement du coffre {v["i"]} est déjà dépensé ou pas confirmé')
        lock = self._lock_of(root, v)
        outputs = [(leg['amount'], bytes.fromhex(plan['dest_spk']))]
        if change_v:
            outputs.append((leg['change'], bytes.fromhex(change_v['spk'])))
        tx, raw, checks, fig = self._sign_core(v, lock, f, outputs, leg['fee'] + leg['absorbed'], J)

        # ---- written before the node sees it
        with self.lock:
            v['spend'] = {'txid': tx.txid(), 'hex': raw, 'fee': leg['fee'] + leg['absorbed'], 'vsize': tx.vsize(),
                          'to': [] if cpfp else [{'amount': leg['amount'], 'address': None if fund124 else plan['to'],
                                                  **({'legacy': plan['legacy']} if fund124 else {})}],
                          **({'nonstandard': True, 'legacy': plan['legacy']} if fund124 else {}),
                          'change': {'amount': leg['amount'], 'address': plan['to'], 'i': plan['dest_vault']} if cpfp else
                          ({'amount': leg['change'], 'address': change_v['address'], 'i': change_v['i']} if change_v else None),
                          'plan': plan['id'], 'signed_at': _now(), 'revealed': False, 'onchain': False,
                          'proofs': {'checks': {k: dict(c) for k, c in checks.items()}, 'figures': fig}}
            self.store.write_state(self.state)
        J['txid'] = tx.txid()

        J['step'] = 'node'
        if fund124:
            checks['node'] = self._node_check(raw)
        else:
            acc = self.node.test_accept(raw)
            checks['node'] = {'ok': bool(acc.get('allowed')), 'detail': acc.get('reject-reason') or 'accepté par le mempool'}
        if checks['node']['ok'] is False:
            with self.lock:                 # never shown to anyone: the vault may sign again
                v['spend'] = None
                self.store.write_state(self.state)
            raise WalletError('le nœud refuse la transaction : ' + str(checks['node']['detail']))

        J['step'] = 'broadcast'
        with self.lock:
            v['spend']['revealed'] = True
            v['spend']['proofs']['checks'] = {k: dict(c) for k, c in checks.items()}
            if fund124:
                L['pending'] = {'txid': tx.txid(), 'vout': 0, 'amount': leg['amount'], 'vault': v['i'], 'at': _now()}
            self.store.write_state(self.state)
        if fund124:
            try:
                receipt = self._push_nonstandard(raw)
            except WalletError as e:
                with self.lock:
                    v['spend']['submit_error'] = str(e)
                    self.store.write_state(self.state)
                raise WalletError(f'{e} — le dépôt est signé et gardé : renvoie-le depuis le coffre 124 bits')
            with self.lock:
                v['spend'].update(receipt=receipt, submitted_at=_now())
                self.store.write_state(self.state)
        else:
            self.node.broadcast(raw)
        with self.lock:
            v['spend']['broadcast_at'] = _now()
            self.store.write_state(self.state)
        J['step'] = 'sent'

    def _sign_core(self, v, lock, f, outputs, fee, J):
        """Search, build and check the spend of vault `v` (lock: its PinLock) funded by `f` (txid, vout, amount),
        paying `outputs` [(sats, scriptPubKey)]. Returns (tx, raw hex, checks, figures). Nothing leaves the machine
        here; the caller writes the spend down before it does anything else with it."""
        amount = f['amount']
        tx = Tx(2, 0)
        tx.inputs.append(Input(f['txid'], f['vout']))
        tx.outputs = list(outputs)
        if sum(a for a, _ in tx.outputs) + fee != amount or any(a <= 0 for a, _ in tx.outputs) or fee < 0:
            raise WalletError('montants incohérents : rien n\'est signé')
        J['step'] = 'search'
        J['expected'] = lock.owner_tries()
        t0 = time.time()
        sol, tries = self._search(lock, tx, amount, J)
        J['seconds'] = time.time() - t0
        witness = lock.witness(tx, amount, sol)
        tx.inputs[0].witness = witness
        raw = tx.serialize().hex()
        left = lock.left
        J['step'] = 'verify'
        checks = J['checks']
        checks.update(verify_spend(tx, amount, bytes.fromhex(v['spk'])))
        if not all(checks[k]['ok'] is not False for k in ('model', 'relay', 'consensus', 'tamper')) or not checks['model']['ok']:
            raise WalletError('une vérification a refusé la dépense : rien n\'est publié')
        if self.network == 'main' and checks['consensus']['ok'] is not True:
            raise WalletError('mainnet : le vérificateur de consensus de Bitcoin Core est obligatoire')
        if fee < tx.vsize():
            raise WalletError('frais sous 1 sat/vB : rien n\'est publié')
        fig = {'level': v['level'], 'arrangements_left': left, 'cutoff': lock.cutoff,
               'forgery_log2': round(math.log2(lock.forgery_bound(left)), 2),
               'signer_log2': round(math.log2(lock.owner_tries()), 2), 'tries': tries,
               'seconds': round(J['seconds'], 1), 'rate': J.get('rate'),
               'solver': os.path.basename(J.get('solver') or self.solver_path or 'python'),
               'commitments': lock.n, 'positions': lock.h, 'pins': lock.k, 'hash_bits': 160,
               'script_bytes': len(lock.script), 'ops': lock.ops(), 'vsize': tx.vsize(),
               'sequence': tx.inputs[0].sequence, 'locktime': tx.locktime,
               'revealed': sorted(j for j, _ in sol)}
        return tx, raw, checks, fig

    def _search(self, lock, tx, amount, J):
        """upstream's search (qsb2.solver.search) in short runs, for progress and cancel: same jobs, same order of
        tries, every hit checked again in Python."""
        if not self.solver_path:
            if not self.state['test_limits']:
                raise WalletError('aucun solveur natif : impossible de signer à ce niveau')
            sol, tries = lock.search(tx, amount)
            J['tries'] = tries
            return sol, tries
        jobdir = self.store.clean_jobs()
        tok = solver._job_dir.set(jobdir)
        path = self.solver_path
        J['solver'] = os.path.basename(path)

        def setup(path):
            cpu = solver.is_cpu(path)
            chunk = 1 << 27 if cpu else 1 << 29
            batch = solver.launch_tries(J['expected'], path, solver.CPU_FULL_BATCH if cpu else solver.FULL_LOAD_BATCH)
            return cpu, chunk, batch, ['--max-hits', 1] + ([] if cpu else ['--batch', batch])
        try:
            cpu, chunk, batch, args = setup(path)
            tries, secs, seq = 0, 0.0, 1
            while True:
                tx.inputs[0].sequence = SEQ_NO_RELATIVE | seq
                start = solver.LOCKTIME_START
                while start < solver.LOCKTIME_START + solver.LOCKTIME_COUNT:
                    if self.job['cancel']:
                        raise WalletError('annulé')
                    try:
                        lines = solver._run(path, [solver.job(lock, tx, amount, start, chunk)], args, cpu_batch=batch)
                    except RuntimeError as e:
                        fallback = cpu_solvers()
                        if cpu or not fallback:
                            raise WalletError(f'le solveur a échoué : {e}')
                        # the GPU build failed (no driver, card busy...): the same search goes on with the CPU
                        J['gpu_error'] = str(e)[:300]
                        path = fallback[0]
                        J['solver'] = os.path.basename(path)
                        cpu, chunk, batch, args = setup(path)
                        continue
                    start += chunk
                    for l in lines:
                        if l and l[0] == 'DONE':
                            d = dict(w.split('=') for w in l[1:])
                            tries += int(d['searched'])
                            secs += float(d['seconds'])
                    J['tries'], J['rate'] = tries, (tries / secs if secs else None)
                    for l in lines:
                        if l and l[0] == 'HIT':
                            tx.locktime = int(dict(w.split('=') for w in l[1:])['b'])
                            sol = lock.try_tx(tx, amount)
                            if sol and lock.items_ok(tx, amount, sol):
                                if J['rate']:
                                    with self.lock:
                                        b = self.state.get('bench') or {}
                                        b.update(rate=J['rate'], solver=os.path.basename(path), at=_now())
                                        self.state['bench'] = b
                                return sol, tries
                seq += 1
        finally:
            solver._job_dir.reset(tok)
            self.store.clean_jobs()

    def _vault_at(self, i):
        i = int(i)
        if not 0 <= i < len(self.state['vaults']):
            raise WalletError('coffre inconnu')
        return self.state['vaults'][i]

    def discard(self, i):
        """Forget a spend that was signed but never left this machine (the node refused it, or the app stopped
        before testing it). Its openings were never shown, so the vault may sign again."""
        with self.lock:
            v = self._vault_at(i)
            s = v.get('spend')
            if not s:
                raise WalletError('aucune dépense à oublier')
            if s.get('revealed') or s.get('onchain'):
                raise WalletError('cette dépense a pu quitter la machine : elle ne peut plus être oubliée')
            v['spend'] = None
            self.store.write_state(self.state)

    def rebroadcast(self, i):
        with self.lock:
            v = self._vault_at(i)
            s = v.get('spend')
            if not s or not s.get('hex'):
                raise WalletError('aucune dépense signée pour ce coffre')
            s['revealed'] = True
            self.store.write_state(self.state)
        if s.get('nonstandard'):
            return self._push_nonstandard(s['hex'])
        return self.node.broadcast(s['hex'])

    # ================================================================ quantum exposure audit
    @property
    def audit(self):
        if getattr(self, '_audit', None) is None:
            self._audit = Audit(self.node, self.network, notify=getattr(self, 'notify', None))
        return self._audit

    def audit_start(self, text, full=False, since_year=None):
        if self.node is None:
            raise WalletError('l’audit lit la blockchain : lance-le sur ton Umbrel, pas sur le signataire')
        try:
            return self.audit.start(text, full, since_year)
        except AuditError as e:
            raise WalletError(str(e))

    def audit_psbt(self, outpoints, feerate=None):
        """The migration PSBT, to a fresh vault kept for it."""
        if feerate is None:
            feerate = self.feerates().get(self.state['settings']['fee'])
            if feerate is None:
                raise WalletError('ton nœud n’a pas encore d’estimation de frais : indique un taux')
        with self.lock:
            mig = self.audit.state and self.audit.state.get('migration')
            v = None
            if mig and not mig.get('txid'):
                v = self.state['vaults'][mig['vault']]      # the vault already kept for an unfinished migration
                if v.get('seen'):
                    v = None
            if v is None:
                fresh = self._fresh()
                if not fresh:
                    raise WalletError('plus de coffre libre : prépare de nouvelles adresses')
                v = fresh[0]
            v['role'] = 'migration'
            self.store.write_state(self.state)
        try:
            return self.audit.migration_psbt(outpoints, v, feerate)
        except AuditError as e:
            raise WalletError(str(e))

    def audit_finalize(self, signed):
        st = self.audit.state
        if not st or not st.get('migration'):
            raise WalletError('aucune migration préparée')
        v = self.state['vaults'][st['migration']['vault']]
        try:
            out = self.audit.finalize(signed, v['spk'])
        except (AuditError, RPCError) as e:
            raise WalletError(str(e))
        self.sync()
        return out

    # ================================================================ settings
    def set_settings(self, fee=None):
        """The fee preference. The level is fixed when the wallet is made: the phrase restores the vaults of that
        level."""
        with self.lock:
            s = self.state['settings']
            if fee is not None:
                if fee not in ('eco', 'normal', 'rapide'):
                    raise WalletError('préférence de frais inconnue')
                s['fee'] = fee
            self.store.write_state(self.state)
            return s
