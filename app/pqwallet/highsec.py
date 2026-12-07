"""The high-security vault: PQSB's legacy lock with four components, at 124 bits.

A SegWit vault (P2WSH, level 80) bounds a forger's work by 2^80; the legacy lock bounds it by 2^124, for coins kept a
long time. The price: its script (about 10 kB) is the output itself, a bare scriptPubKey that no address names, and
both the deposit and the withdrawal are nonstandard transactions. Bitcoin Core relays neither; a miner takes them
directly (MARA's Slipstream, see slipstream.py). Its fees are higher (the deposit is about 11,000 vB) and a block of
that miner is needed, so it is a safe, not a purse.

The locks come from the recovery phrase like the SegWit vaults (derive.derive_legacy_lock: upstream's draws, the
randomness of the phrase), so the 24 words restore them too. Each lock is paid once and spent once, whole: a second
payment to it could never be spent (it would show more openings), so the wallet never pays one twice.

Rules kept as for the SegWit vaults: only a confirmed deposit is spent; the spend is written down before it can
leave the machine, and once it may have left, the lock never signs again; every spend passes upstream's script
model, Bitcoin Core's consensus library (required on mainnet) and a one-satoshi tamper test before it is sent.
"""
import hashlib
import math
import os
import time
import uuid

from . import derive, slipstream
from .node import RPCError

from qsb2 import check, legacy, legacy_four, legacy_four_solver, model, solver
from qsb2.script import parse, push_value
from qsb2.tx import Tx, Input, parse_tx, script_of_address, dust

LEGACY_AHEAD = 1          # unpaid high-security locks kept ready (derived and watched)
LEGACY_GAP = 2            # unpaid locks in a row that end a restore
# testmempoolaccept's reasons for a transaction that only the relay rules refuse: the expected answer for these
# transactions, which then go to a miner directly. Anything else is a real refusal.
NONSTANDARD = {'scriptpubkey', 'scriptsig-size', 'tx-size', 'bad-txns-nonstandard-inputs', 'scriptsig-not-pushonly'}


def _now():
    return int(time.time())


def _stack(tx):
    return [push_value(o, it) for o, it in parse(tx.inputs[0].script_sig)]


def verify_legacy_spend(tx, fund_hex, vout, script):
    """The checks of a signed spend of a high-security vault, from the transaction and the one that paid the lock."""
    out = {}
    fund = parse_tx(bytes.fromhex(fund_hex))
    value, spk = fund.outputs[vout]
    if spk != script or (tx.inputs[0].txid, tx.inputs[0].vout) != (fund.txid(), vout):
        bad = {'ok': False, 'detail': 'la dépense ne prend pas ce coffre'}
        return {'model': bad, 'relay': bad, 'consensus': bad, 'tamper': bad}
    ok, why, peak = model.run(script, _stack(tx), tx, 0)
    out['model'] = {'ok': ok, 'detail': f'{why}, pile max {peak}'}
    raw = tx.serialize().hex()
    out['relay'] = {'ok': None, 'detail': f'{len(raw) // 2:,} octets, hors règles de relais standard : remise directe à un mineur'}
    cons = check.consensus(raw, fund_hex, vout)
    out['consensus'] = {'ok': cons, 'detail': 'Bitcoin Core libbitcoinconsensus' if cons is not None else 'non installé'}
    bad = legacy.spend_tx((tx.inputs[0].txid, vout), tx.inputs[0].sequence, tx.locktime,
                          [(tx.outputs[0][0] - 1, tx.outputs[0][1])] + list(tx.outputs[1:]))
    bad.inputs[0].script_sig = tx.inputs[0].script_sig
    bad_ok, bad_why, _ = model.run(script, _stack(bad), bad, 0)
    bad_cons = check.consensus(bad.serialize().hex(), fund_hex, vout)
    out['tamper'] = {'ok': (not bad_ok) and bad_cons is not True, 'detail': f'1 sat de moins → refusé ({bad_why})'}
    return out


class HighSecMixin:
    """The high-security vaults of Wallet. state['legacy']: one entry per lock derived, in order."""

    # ---------------------------------------------------------------- locks
    def _legacy_list(self):
        return self.state.setdefault('legacy', [])

    def _legacy_lock(self, root, L):
        lock = derive.derive_legacy_lock(root, self.network, L['i'], L['level'], test=self.state['test_limits'])
        if lock.script.hex() != L['script']:
            raise self.Error(f'le coffre 124 bits n°{L["i"] + 1} ne correspond pas à cette phrase')
        return lock

    def _legacy_derive(self, root, count):
        new = []
        for _ in range(count):
            i = len(self._legacy_list())
            lock = derive.derive_legacy_lock(root, self.network, i, test=self.state['test_limits'])
            L = {'i': i, 'level': derive.LEGACY_LEVEL, 'created': _now(), 'watched': False, 'funding': None,
                 'extra': [], 'spend': None, 'pending': None, **derive.legacy_public_info(lock)}
            self._legacy_list().append(L)
            new.append(L)
        return new

    def _legacy_watch(self, timestamp):
        with self.lock:
            todo = [L for L in self._legacy_list() if not L.get('watched')]
        if todo:
            self.node.import_scripts([(L['script'], f'pqsb-124-{L["i"]}') for L in todo], timestamp)
            with self.lock:
                for L in todo:
                    L['watched'] = True
                self.store.write_state(self.state)
        return todo

    def _legacy_unused(self):
        return [L for L in self._legacy_list() if not L.get('funding') and not L.get('pending') and not L.get('extra')]

    def _legacy_topup(self, root, timestamp='now'):
        with self.lock:
            need = LEGACY_AHEAD - len(self._legacy_unused())
            if need > 0:
                self._legacy_derive(root, need)
        self._legacy_watch(timestamp)

    def _legacy_restore(self, root):
        """After the SegWit vaults: the high-security locks of the phrase, until LEGACY_GAP in a row were never paid."""
        while True:
            with self.lock:
                Ls = self._legacy_list()
                used = [L['i'] for L in Ls if L.get('funding') or L.get('extra')]
                need = (max(used) + 1 if used else 0) + LEGACY_GAP - len(Ls)
                if need <= 0:
                    break
                self._legacy_derive(root, need)
            self._legacy_watch(self.state['birth']['time'])
            self.sync()

    def legacy_enable(self, password):
        """Prepares the first high-security vault of a wallet made before they existed (derives it from the phrase)."""
        self._legacy_require()
        self._legacy_topup(self._root(password))
        return self.legacy_view()

    def _legacy_require(self):
        if self.mode != 'hot':
            raise self.Error('le coffre 124 bits se signe sur ce wallet seulement (pas en mode signataire hors ligne)')

    # ---------------------------------------------------------------- chain
    def _legacy_apply(self, confs, height, btime):
        Ls = self._legacy_list()
        if not Ls:
            return
        by_spk = {L['script']: L for L in Ls}
        outs, spent_by = {}, {}
        for txid, t in self.txcache.items():
            if txid not in confs:
                continue
            for n, (amount, _addr, spk) in enumerate(t['vout']):
                if spk in by_spk:
                    outs.setdefault(spk, []).append({'txid': txid, 'vout': n, 'amount': amount, 'confs': confs[txid],
                                                     'height': height.get(txid), 'time': btime.get(txid) or t['time']})
            for prev in t['vin']:
                if prev[0]:
                    spent_by[prev] = txid
        vault_spks = {v['spk']: v for v in self.state['vaults']}
        for L in Ls:
            os_ = sorted(outs.get(L['script'], []), key=lambda o: (o['height'] or 1 << 40, o['txid'], o['vout']))
            if not os_:
                L['funding'], L['extra'] = None, []
                continue
            spent = [o for o in os_ if (o['txid'], o['vout']) in spent_by]
            old = L.get('funding')
            if spent:
                fund = spent[0]
            elif old and any((o['txid'], o['vout']) == (old['txid'], old['vout']) for o in os_):
                fund = next(o for o in os_ if (o['txid'], o['vout']) == (old['txid'], old['vout']))
            else:
                fund = max(os_, key=lambda o: o['amount'])
            L['funding'] = fund
            L['extra'] = [dict(o, spent=(o['txid'], o['vout']) in spent_by) for o in os_ if o is not fund]
            if L.get('pending') and L['pending'].get('txid') == fund['txid']:
                L['pending'] = None
            sp = spent_by.get((fund['txid'], fund['vout']))
            rec = L.get('spend') or {}
            if sp:
                t = self.txcache[sp]
                rec.update({'txid': sp, 'confs': confs[sp], 'height': height.get(sp), 'time': btime.get(sp) or t['time'],
                            'onchain': True, 'revealed': True,
                            'to': [{'amount': a, 'address': ad, **({'i': vault_spks[spk]['i']} if spk in vault_spks else {})}
                                   for a, ad, spk in t['vout']],
                            'fee': fund['amount'] - sum(a for a, _, _ in t['vout'])})
                if rec.get('hex') is None:
                    rec['hex'] = t['hex']
                L['spend'] = rec
                for a, ad, spk in t['vout']:
                    if spk in vault_spks:
                        vault_spks[spk]['role'] = vault_spks[spk].get('role') or 'change'
            elif rec:
                rec['onchain'] = False
                L['spend'] = rec

    def legacy_status(self, L):
        f, s = L.get('funding'), L.get('spend')
        if not f:
            return 'depositing' if L.get('pending') else 'empty'
        if s and s.get('onchain'):
            return 'spent' if s['confs'] > 0 else 'spending'
        if s and s.get('hex'):
            return 'signed'
        return 'protected' if f['confs'] >= self.min_conf else 'incoming'

    def legacy_balance(self):
        safe = coming = 0
        for L in self._legacy_list():
            s = self.legacy_status(L)
            if s in ('protected', 'signed'):
                safe += L['funding']['amount']
            elif s == 'incoming':
                coming += L['funding']['amount']
            elif s == 'depositing':
                coming += L['pending']['amount']
        return {'safe': safe, 'incoming': coming}

    def legacy_view(self):
        with self.lock:
            Ls = self._legacy_list()
            items = []
            for L in Ls:
                s = self.legacy_status(L)
                if s == 'empty' and not L.get('extra'):
                    continue
                items.append(self._legacy_item(L, s))
            ready = self._legacy_unused()
            return {'enabled': bool(Ls), 'mode': self.mode, 'items': items, 'balance': self.legacy_balance(),
                    'ready': bool(ready), 'figures': (ready[0] if ready else (Ls[0] if Ls else {})).get('figures'),
                    'service': slipstream.url() if (self.network == 'main' or slipstream.configured()) else 'nœud local',
                    'deposit_vbytes': self._deposit_vsize_hint(), 'rate': (self.state.get('bench124') or {}).get('rate')}

    def _legacy_item(self, L, s=None):
        out = {k: L.get(k) for k in ('i', 'level', 'figures', 'funding', 'extra', 'created', 'pending', 'script_sha256',
                                      'spend_base')}
        out['status'] = s or self.legacy_status(L)
        if L.get('spend'):
            out['spend'] = {k: L['spend'].get(k) for k in ('txid', 'confs', 'height', 'time', 'to', 'fee', 'vsize', 'proofs',
                                                           'onchain', 'revealed', 'plan', 'signed_at', 'receipt',
                                                           'submitted_at', 'submit_error')}
        return out

    def _legacy_at(self, i):
        i = int(i)
        Ls = self._legacy_list()
        if not 0 <= i < len(Ls):
            raise self.Error('coffre 124 bits inconnu')
        return Ls[i]

    def legacy_tx(self, i, which):
        """The raw transaction of a deposit or a spend, to hand to a miner by hand if the service cannot be reached."""
        with self.lock:
            L = self._legacy_at(i)
            if which == 'spend':
                s = L.get('spend') or {}
                if not s.get('hex'):
                    raise self.Error('aucune dépense signée')
                return s['hex']
            p = L.get('pending') or {}
            v = self.state['vaults'][p['vault']] if p.get('vault') is not None else None
            if not v or not (v.get('spend') or {}).get('hex'):
                raise self.Error('aucun dépôt en attente')
            return v['spend']['hex']

    # ---------------------------------------------------------------- submission
    def _push_nonstandard(self, raw):
        """To a miner directly (Slipstream) on mainnet, or where a service is configured; else the node (regtest
        and test networks started with -acceptnonstdtxn=1)."""
        if self.network == 'main' or slipstream.configured():
            try:
                return slipstream.submit(raw)
            except slipstream.SubmitError as e:
                raise self.Error(str(e))
        try:
            return {'code': 200, 'answer': {'node': self.node.broadcast(raw)}}
        except RPCError as e:
            raise self.Error(f'le nœud refuse (lance-le avec -acceptnonstdtxn=1 sur un réseau de test) : {e.message}')

    def _node_check(self, raw):
        """testmempoolaccept: allowed, or refused by a relay rule only (expected here): ok None. Else a real refusal."""
        acc = self.node.test_accept(raw)
        why = acc.get('reject-reason')
        if acc.get('allowed'):
            return {'ok': True, 'detail': 'accepté par le mempool'}
        if why in NONSTANDARD:
            return {'ok': None, 'detail': f'hors règles de relais ({why}) : attendu, remise directe à un mineur'}
        return {'ok': False, 'detail': str(why)}

    def legacy_resubmit(self, i, which='spend'):
        raw = self.legacy_tx(i, which)
        receipt = self._push_nonstandard(raw)
        with self.lock:
            L = self._legacy_at(i)
            target = L['spend'] if which == 'spend' else self.state['vaults'][L['pending']['vault']]['spend']
            target.update(receipt=receipt, submitted_at=_now(), submit_error=None, revealed=True)
            self.store.write_state(self.state)
        return receipt

    # ---------------------------------------------------------------- deposit: a SegWit vault pays a lock
    def _deposit_vsize_hint(self):
        Ls = self._legacy_unused()
        vs = [v for v in self.state['vaults'] if v.get('witness')]
        if not Ls or not vs:
            return None
        return derive.spend_vsize(vs[0]['witness'], [bytes.fromhex(Ls[0]['script']), b'\x00\x20' + bytes(32)])

    def plan_legacy_deposit(self, amount=None, feerate=None, whole=False):
        """One SegWit vault pays one high-security lock (never two payments to a lock: the second could never be spent).
        whole: the vault's whole content goes in, no change."""
        self._legacy_require()
        with self.lock:
            if self.job and self.job['state'] == 'running':
                raise self.Error('une signature est déjà en cours')
            if self.network == 'main' and not os.path.exists(check.VERIFIER):
                raise self.Error('mainnet : le vérificateur de consensus de Bitcoin Core est absent de cette installation')
            ready = self._legacy_unused()
            if not ready:
                raise self.Error('active d’abord le coffre 124 bits (il se prépare depuis ta phrase, avec ton mot de passe)')
            L = ready[0]
            script = bytes.fromhex(L['script'])
            feerate = self._feerate_for(feerate)
            coins = sorted(self.spendable(), key=lambda v: v['funding']['amount'])
            if not coins:
                raise self.Error('aucun coffre confirmé à déposer')
            fresh = self._fresh()
            change_spk = bytes.fromhex(fresh[0]['spk']) if fresh else b'\x00\x20' + bytes(32)

            def fee_for(v, with_change):
                vs = derive.spend_vsize(v['witness'], [script] + ([change_spk] if with_change else []))
                return math.ceil(vs * feerate), vs

            if whole:
                v = coins[-1]
                fee, vs = fee_for(v, False)
                pay = v['funding']['amount'] - fee
                if pay < 10_000:
                    raise self.Error('les frais dépassent le contenu du plus gros coffre')
                legs = [{'vault': v['i'], 'amount': pay, 'fee': fee, 'vsize': vs, 'change': None, 'absorbed': 0}]
            else:
                amount = int(amount or 0)
                if amount < 10_000:
                    raise self.Error('dépôt minimum : 10 000 sats (le retrait coûte à lui seul environ 1 750 octets de frais)')
                legs = self._choose(coins, amount, fee_for, feerate, 546)
                if len(legs) != 1:
                    raise self.Error('un dépôt vient d’un seul coffre : aucun ne couvre ce montant seul '
                                     '(dépose le plus gros coffre en entier, ou un montant plus petit)')
            leg = legs[0]
            pid = uuid.uuid4().hex[:12]
            rate = (self.state.get('bench') or {}).get('rate')
            expected = 2 ** self.state['vaults'][leg['vault']]['figures']['signer_log2']
            plan = {'id': pid, 'kind': 'legacy-fund', 'legacy': L['i'], 'to': f'Coffre 124 bits n°{L["i"] + 1}',
                    'dest_spk': L['script'], 'feerate': feerate, 'legs': legs, 'amount': leg['amount'],
                    'fee': leg['fee'] + leg['absorbed'], 'created': time.time(), 'expected_tries': expected,
                    'eta': expected / rate if rate else None,
                    'withdraw_bytes': L['spend_base'] - 12,          # to a P2WPKH output, for the fee shown ahead
                    'service': slipstream.url() if (self.network == 'main' or slipstream.configured()) else 'nœud local'}
            self.plans[pid] = plan
            return plan

    def _feerate_for(self, feerate):
        if feerate is None:
            feerate = self.feerates().get(self.state['settings']['fee'])
        if feerate is None:
            if self.network == 'main':
                raise self.Error('ton nœud n’a pas encore d’estimation de frais : réessaie dans quelques minutes')
            feerate = 2.0
        feerate = float(feerate)
        if not 1.0 <= feerate <= 1000:
            raise self.Error('frais entre 1 et 1000 sat/vB')
        return feerate

    # ---------------------------------------------------------------- withdrawal: the lock pays out, whole
    def plan_legacy_spend(self, i, to=None, feerate=None):
        """The whole lock to `to`, or back to a fresh SegWit vault of this wallet when `to` is empty."""
        self._legacy_require()
        with self.lock:
            if self.job and self.job['state'] == 'running':
                raise self.Error('une signature est déjà en cours')
            if self.network == 'main' and not os.path.exists(check.VERIFIER):
                raise self.Error('mainnet : le vérificateur de consensus de Bitcoin Core est absent de cette installation')
            L = self._legacy_at(i)
            s = self.legacy_status(L)
            if s != 'protected':
                raise self.Error({'incoming': 'le dépôt n’est pas encore confirmé', 'signed': 'une dépense est déjà signée',
                                  'spending': 'déjà en cours de retrait', 'spent': 'déjà retiré'}.get(s, 'rien à retirer'))
            to = (to or '').strip()
            back = not to
            if back:
                fresh = self._fresh()
                if not fresh:
                    raise self.Error('plus de coffre libre')
                dest, to, dvault = bytes.fromhex(fresh[0]['spk']), fresh[0]['address'], fresh[0]['i']
            else:
                try:
                    dest = script_of_address(to, self.network)
                except (ValueError, IndexError) as e:
                    raise self.Error(f'adresse invalide pour {self.network} : {e}')
                dvault = next((v['i'] for v in self.state['vaults'] if v['spk'] == dest.hex()), None)
                if dvault is not None:
                    back = True
            feerate = self._feerate_for(feerate)
            size = L['spend_base'] + len(dest) - 34
            fee = math.ceil(size * feerate)
            amount = L['funding']['amount'] - fee
            if amount < dust(dest):
                raise self.Error(f'les frais ({fee} sats) ne laissent rien à retirer')
            pid = uuid.uuid4().hex[:12]
            rate = (self.state.get('bench124') or {}).get('rate')
            expected = 2 ** L['figures']['signer_log2']
            plan = {'id': pid, 'kind': 'legacy-spend', 'legacy': L['i'], 'to': to, 'dest_spk': dest.hex(),
                    'dest_vault': dvault if back else None, 'feerate': feerate, 'amount': amount, 'fee': fee,
                    'created': time.time(), 'expected_tries': expected, 'eta': expected / rate if rate else None,
                    'legs': [{'vault': None, 'legacy': L['i'], 'amount': amount, 'fee': fee, 'vsize': size,
                              'change': None, 'absorbed': 0, 'kind': 'legacy-spend'}],
                    'service': slipstream.url() if (self.network == 'main' or slipstream.configured()) else 'nœud local'}
            self.plans[pid] = plan
            return plan

    def _legacy_solver(self):
        """The solver for the legacy search: as upstream's default_legacy_solver, on the build this app picked
        (None: Python on every core, faster than search_cpu where the CPU has SHA instructions)."""
        p = self.solver_path
        if not p:
            return None
        if os.path.basename(p) == 'search_cpu' and solver.cpu_has_sha():
            return None
        return p

    def _run_legacy_spend(self, plan, root):
        J = self.job['legs'][0]
        J['step'] = 'prepare'
        with self.lock:
            L = self._legacy_at(plan['legacy'])
            if self.legacy_status(L) != 'protected':
                raise self.Error('ce coffre 124 bits n’est plus disponible')
            rec = L.get('spend')
            if rec and rec.get('revealed'):
                raise self.Error('ce coffre a déjà une dépense publiée : il ne signera jamais une seconde fois')
            f = dict(L['funding'])
            if plan.get('dest_vault') is not None:
                self.state['vaults'][plan['dest_vault']]['role'] = 'change'
                self.store.write_state(self.state)
        out = self.node.txout(f['txid'], f['vout'], True)
        if not out or int(out.get('confirmations', 0)) < self.min_conf:
            raise self.Error('le dépôt de ce coffre est déjà dépensé ou pas confirmé')
        fund_hex = (self.txcache.get(f['txid']) or {}).get('hex') or self.node.wallet_tx(f['txid'])['hex']
        lock = self._legacy_lock(root, L)
        outputs = [(plan['amount'], bytes.fromhex(plan['dest_spk']))]
        if plan['amount'] + plan['fee'] != f['amount']:
            raise self.Error('montants incohérents : rien n’est signé')

        J['step'] = 'search'
        J['expected'] = 2 ** L['figures']['signer_log2']
        J['log'] = []
        path = self._legacy_solver()
        J['solver'] = os.path.basename(path) if path else 'python'
        t0 = time.time()
        jobdir = self.store.clean_jobs()
        tok = solver._job_dir.set(jobdir)
        log = lambda m: J['log'].append(str(m)[:300])
        try:
            try:
                if path:
                    seq, lt, sol, fig = legacy_four_solver.search(lock, (f['txid'], f['vout']), outputs, path, log=log)
                else:
                    seq, lt, sol, fig = legacy_four.search(lock, (f['txid'], f['vout']), outputs, log=log)
            except (RuntimeError, SystemExit) as e:
                if not path:
                    raise self.Error(f'la recherche a échoué : {e}')
                J['gpu_error'] = str(e)[:300]               # the build failed (GPU busy, no driver...): Python goes on
                J['solver'] = 'python'
                seq, lt, sol, fig = legacy_four.search(lock, (f['txid'], f['vout']), outputs, log=log)
        finally:
            solver._job_dir.reset(tok)
            self.store.clean_jobs()
        J['seconds'] = time.time() - t0
        J['tries'] = int(fig.get('nonce_tries', 0) + sum(fig.get('subset_tries', [])))
        J['rate'] = J['tries'] / J['seconds'] if J['seconds'] else None
        tx = legacy.spend_tx((f['txid'], f['vout']), seq, lt, outputs)
        tx.inputs[0].script_sig = lock.script_sig(tx, sol)
        raw = tx.serialize().hex()

        J['step'] = 'verify'
        checks = J['checks']
        checks.update(verify_legacy_spend(tx, fund_hex, f['vout'], lock.script))
        if not checks['model']['ok'] or checks['consensus']['ok'] is False or not checks['tamper']['ok']:
            raise self.Error('une vérification a refusé la dépense : rien n’est publié')
        if self.network == 'main' and checks['consensus']['ok'] is not True:
            raise self.Error('mainnet : le vérificateur de consensus de Bitcoin Core est obligatoire')
        size = len(raw) // 2
        if plan['fee'] < size:
            raise self.Error('frais sous 1 sat/vB : rien n’est publié')
        figs = {'level': L['level'], 'signer_log2': L['figures']['signer_log2'],
                'forgery_log2': L['figures']['forgery_log2'], 'tries': J['tries'], 'seconds': round(J['seconds'], 1),
                'rate': J['rate'], 'solver': J['solver'], 'script_bytes': len(lock.script), 'ops': lock.ops(),
                'vsize': size, 'sequence': seq, 'locktime': lt, 'picks': [int(x) for x in sol.get('pick', [])],
                'lengths': list(lock.D), 'list': lock.K, 'opens': list(lock.t), 'hash_bits': 160}
        with self.lock:
            L['spend'] = {'txid': tx.txid(), 'hex': raw, 'fee': plan['fee'], 'vsize': size, 'plan': plan['id'],
                          'to': [{'amount': plan['amount'], 'address': plan['to'],
                                  **({'i': plan['dest_vault']} if plan.get('dest_vault') is not None else {})}],
                          'signed_at': _now(), 'revealed': False, 'onchain': False,
                          'proofs': {'checks': {k: dict(c) for k, c in checks.items()}, 'figures': figs}}
            if J['rate']:
                self.state['bench124'] = {'rate': J['rate'], 'solver': J['solver'], 'at': _now()}
            self.store.write_state(self.state)
        J['txid'] = tx.txid()

        J['step'] = 'node'
        checks['node'] = self._node_check(raw)
        if checks['node']['ok'] is False:
            with self.lock:                 # never shown to anyone: the lock may sign again
                L['spend'] = None
                self.store.write_state(self.state)
            raise self.Error('le nœud refuse la transaction : ' + checks['node']['detail'])

        J['step'] = 'broadcast'
        with self.lock:
            L['spend']['revealed'] = True
            L['spend']['proofs']['checks'] = {k: dict(c) for k, c in checks.items()}
            self.store.write_state(self.state)
        try:
            receipt = self._push_nonstandard(raw)
        except self.Error as e:
            with self.lock:
                L['spend']['submit_error'] = str(e)
                self.store.write_state(self.state)
            raise self.Error(f'{e} — la dépense est signée et gardée : renvoie-la depuis le coffre 124 bits')
        with self.lock:
            L['spend'].update(receipt=receipt, submitted_at=_now())
            self.store.write_state(self.state)
        J['step'] = 'sent'
