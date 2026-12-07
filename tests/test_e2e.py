"""End to end on a real Bitcoin Core regtest node, with the real solver and the real lock layouts (level 64 by default
for speed: the same scripts as level 80, fewer tries). PQSB_TEST_L80=1 also signs one send at level 80.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_e2e.py
"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, sats  # noqa: E402
from pqwallet.engine import Wallet, WalletError  # noqa: E402
from pqwallet.node import WATCH_WALLET  # noqa: E402

PASS = 'mot-de-passe-test'
LEVEL = int(os.environ.get('PQSB_TEST_LEVEL', '64'))


def wait(pred, timeout=60, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout')


class E2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = Regtest()
        cls.dir = tempfile.mkdtemp(prefix='pqsb-e2e-')
        cls.w = Wallet(cls.dir, cls.rt.node, level=LEVEL)
        tok, words = cls.w.new_words()
        cls.words = words
        cls.w.create(PASS, token=tok)
        cls.w.benchmark()

    @classmethod
    def tearDownClass(cls):
        cls.rt.stop()

    # ---------------------------------------------------------------- helpers
    def sync_until(self, pred, timeout=30):
        def p():
            self.w.sync()
            return pred()
        wait(p, timeout)

    def receive(self, amount, new=True):
        r = self.w.receive_address(fresh=False)
        txid = self.rt.pay(r['address'], amount)
        self.sync_until(lambda: self.w.state['vaults'][r['i']].get('seen'))
        return r, txid

    def run_plan(self, plan):
        self.w.execute(plan['id'], PASS)
        wait(lambda: self.w.job['state'] != 'running', timeout=1800, step=0.5)
        self.assertEqual(self.w.job['state'], 'done', self.w.job.get('error'))
        return self.w.job

    def ext(self):
        return self.rt.payer('getnewaddress', '', 'bech32m')

    # ---------------------------------------------------------------- tests, in order
    def test_1_receive_and_confirm(self):
        r, _ = self.receive(400_000)
        v = self.w.state['vaults'][r['i']]
        self.assertEqual(self.w.status_of(v), 'incoming')
        self.assertEqual(self.w.overview()['balance']['incoming'], 400_000)
        with self.assertRaises(WalletError):          # unconfirmed: never signed for
            self.w.plan(self.ext(), amount=10_000)
        self.rt.mine(1)
        self.sync_until(lambda: self.w.status_of(v) == 'protected')
        # the address is replaced as soon as it is paid
        self.assertNotEqual(self.w.receive_address()['address'], r['address'])
        # the node only knows addresses: no private key in its wallet
        info = self.rt.call('getwalletinfo', wallet=WATCH_WALLET)
        self.assertFalse(info['private_keys_enabled'])

    def test_2_send_with_change(self):
        dest = self.ext()
        p = self.w.plan(dest, amount=150_000, feerate=3)
        self.assertEqual(len(p['legs']), 1)
        leg = p['legs'][0]
        self.assertIsNotNone(leg['change'])
        job = self.run_plan(p)
        checks = job['legs'][0]['checks']
        self.assertTrue(checks['model']['ok'])
        self.assertTrue(checks['relay']['ok'])
        self.assertTrue(checks['tamper']['ok'])
        self.assertTrue(checks['node']['ok'])
        if os.environ.get('PQSB_REQUIRE_VERIFIER'):        # CI: Bitcoin Core's consensus library is built there
            self.assertIs(checks['consensus']['ok'], True)
        txid = job['legs'][0]['txid']
        self.assertIn(txid, self.rt.call('getrawmempool'))
        self.rt.mine(1)
        tx = self.rt.call('getrawtransaction', txid, True, self.rt.call('getbestblockhash'))
        paid = {o['scriptPubKey'].get('address'): sats(o['value']) for o in tx['vout']}
        self.assertEqual(paid[dest], 150_000)
        self.assertEqual(sats(tx['vsize']) // 10**8 if False else tx['vsize'] <= leg['vsize'], True)
        self.sync_until(lambda: any(v.get('role') == 'change' and self.w.status_of(v) == 'protected'
                                    for v in self.w.state['vaults']))
        ov = self.w.overview()
        self.assertEqual(ov['balance']['available'], 400_000 - 150_000 - leg['fee'])
        spent = self.w.state['vaults'][leg['vault']]
        self.assertEqual(self.w.status_of(spent), 'spent')
        self.assertEqual(len(spent['spend']['proofs']['figures']['revealed']), spent['figures']['positions'])

    def test_3_never_signs_twice(self):
        spent = next(v for v in self.w.state['vaults'] if self.w.status_of(v) == 'spent')
        # a plan made by hand for the spent vault: refused before any search
        p = self.w.plan(self.ext(), amount=20_000, feerate=2)
        p['legs'] = [dict(p['legs'][0], vault=spent['i'])]
        self.w.plans[p['id']] = p
        self.w.execute(p['id'], PASS)
        wait(lambda: self.w.job['state'] != 'running')
        self.assertEqual(self.w.job['state'], 'error')
        self.assertIn('plus disponible', self.w.job['error'])
        self.assertEqual(self.w.job['legs'][0]['tries'], 0)
        with self.assertRaises(WalletError):
            self.w.discard(spent['i'])                # a spend that left the machine is never forgotten

    def test_4_wrong_password(self):
        p = self.w.plan(self.ext(), amount=20_000, feerate=2)
        with self.assertRaises(WalletError):
            self.w.execute(p['id'], 'mauvais')
        self.assertTrue(self.w._sign_lock.acquire(blocking=False))
        self.w._sign_lock.release()

    def test_5_address_paid_twice(self):
        r = self.w.receive_address()
        self.rt.pay(r['address'], 120_000)
        self.rt.pay(r['address'], 30_000)
        self.rt.mine(1)
        v = self.w.state['vaults'][r['i']]
        self.sync_until(lambda: len(v.get('extra') or []) == 1 and self.w.status_of(v) == 'protected')
        self.assertEqual(v['funding']['amount'], 120_000)        # the largest is the one spent
        ov = self.w.overview()
        self.assertEqual(ov['balance']['locked'], 30_000)
        self.assertTrue(any(h.get('locked') for h in ov['history']))

    def test_6_multi_leg_send(self):
        self.receive(90_000)
        self.rt.mine(1)
        self.sync_until(lambda: len(self.w.spendable()) == 3)
        coins = sorted(v['funding']['amount'] for v in self.w.spendable())
        before = self.w.overview()['balance']['available']
        amount = coins[-1] + 50_000                   # more than the largest vault
        dest = self.ext()
        p = self.w.plan(dest, amount=amount, feerate=2)
        self.assertGreaterEqual(len(p['legs']), 2)
        self.assertEqual(sum(l['amount'] for l in p['legs']), amount)
        self.run_plan(p)
        self.rt.mine(1)
        self.sync_until(lambda: all(self.w.status_of(self.w.state['vaults'][l['vault']]) == 'spent' for l in p['legs']))
        got = sum(sats(self.rt.payer('getreceivedbyaddress', dest, 1)) for _ in [0])
        self.assertEqual(got, amount)
        self.sync_until(lambda: self.w.overview()['balance']['incoming'] == 0)
        after = self.w.overview()['balance']['available']
        self.assertEqual(after, before - amount - p['fee'])

    def test_7_send_all(self):
        dest = self.ext()
        avail = self.w.overview()['balance']['available']
        p = self.w.plan(dest, send_all=True, feerate=2)
        self.assertEqual(p['amount'] + p['fee'], avail)
        self.run_plan(p)
        self.rt.mine(1)
        self.sync_until(lambda: not self.w.spendable() and self.w.overview()['balance']['total'] == 0)
        self.assertEqual(sats(self.rt.payer('getreceivedbyaddress', dest, 1)), p['amount'])
        self.assertEqual(self.w.overview()['balance']['locked'], 30_000)
        with self.assertRaises(WalletError):
            self.w.plan(dest, amount=10_000)

    def test_8_restore_from_words(self):
        # an incoming payment after a gap of unused addresses, to check the restore walks past it
        for _ in range(5):
            self.w.receive_address(fresh=True)
        r = self.w.receive_address()
        self.rt.pay(r['address'], 77_000)
        self.rt.mine(1)
        self.sync_until(lambda: self.w.status_of(self.w.state['vaults'][r['i']]) == 'protected')
        # a second, unrelated node wallet folder; the same node (the watch wallet is shared, as on one Umbrel
        # after reinstalling the app); a fresh data folder
        self.rt.call('unloadwallet', WATCH_WALLET)
        self.rt.call('createwallet', 'other-host-watch', True, True)   # unrelated wallet, ignored
        import pqwallet.node as nodemod
        old = nodemod.WATCH_WALLET
        nodemod.WATCH_WALLET = 'ristretto-watch-restore'
        try:
            w2 = Wallet(tempfile.mkdtemp(prefix='pqsb-restore-'), self.rt.node, level=LEVEL)
            w2.create('autre-mot-de-passe', words=self.words, restore=True)
            wait(lambda: w2.restore_job['state'] != 'scanning', timeout=300)
            self.assertEqual(w2.restore_job['state'], 'done', w2.restore_job.get('error'))
            a, b = self.w.overview(), w2.overview()
            self.assertEqual(a['balance'], b['balance'])
            sa = {v['i']: v['status'] for v in a['vaults'] if v['status'] != 'waiting'}
            sb = {v['i']: v['status'] for v in b['vaults'] if v['status'] != 'waiting'}
            self.assertEqual(sa, sb)
            self.assertEqual(sorted((h['kind'], h['txid'], h['amount']) for h in a['history']),
                             sorted((h['kind'], h['txid'], h['amount']) for h in b['history']))
            # the restored wallet spends the vault found after the gap
            dest = self.ext()
            p = w2.plan(dest, amount=40_000, feerate=2)
            w2.execute(p['id'], 'autre-mot-de-passe')
            wait(lambda: w2.job['state'] != 'running', timeout=1800, step=0.5)
            self.assertEqual(w2.job['state'], 'done', w2.job.get('error'))
            self.rt.mine(1)
            self.assertEqual(sats(self.rt.payer('getreceivedbyaddress', dest, 1)), 40_000)
        finally:
            nodemod.WATCH_WALLET = old
            self.rt.call('loadwallet', WATCH_WALLET)

    @unittest.skipUnless(os.environ.get('PQSB_TEST_L80'), 'PQSB_TEST_L80=1 signs one send at level 80 (minutes)')
    def test_9_level_80(self):
        d = tempfile.mkdtemp(prefix='pqsb-l80-')
        import pqwallet.node as nodemod
        old = nodemod.WATCH_WALLET
        nodemod.WATCH_WALLET = 'pqsb-l80-watch'
        try:
            w = Wallet(d, self.rt.node, level=80)
            tok, _ = w.new_words()
            w.create(PASS, token=tok)
            r = w.receive_address()
            self.assertEqual(r['level'], 80)
            self.rt.pay(r['address'], 500_000)
            self.rt.mine(1)
            wait(lambda: (w.sync() or True) and w.spendable(), 30)
            dest = self.ext()
            p = w.plan(dest, amount=200_000, feerate=2)
            t = time.time()
            w.execute(p['id'], PASS)
            wait(lambda: w.job['state'] != 'running', timeout=3600, step=1)
            self.assertEqual(w.job['state'], 'done', w.job.get('error'))
            leg = w.job['legs'][0]
            print(f"\n  level 80: {leg['tries']:,} tries in {time.time() - t:.0f} s, {leg['rate'] / 1e6:.1f} M/s; "
                  f"checks {[k for k, c in leg['checks'].items() if c['ok']]}", flush=True)
            self.rt.mine(1)
            self.assertEqual(sats(self.rt.payer('getreceivedbyaddress', dest, 1)), 200_000)
            proofs = w.state['vaults'][p['legs'][0]['vault']]['spend']['proofs']['figures']
            self.assertLess(proofs['forgery_log2'], -80)
        finally:
            nodemod.WATCH_WALLET = old


if __name__ == '__main__':
    unittest.main()
