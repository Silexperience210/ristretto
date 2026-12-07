"""The high-security vault (legacy lock, 124 bits) end to end on a Bitcoin Core regtest node with mainnet relay rules.

The node refuses the deposit and the withdrawal (nonstandard), as on mainnet. A local stand-in for MARA's Slipstream
takes them, and "its miner" mines them with generateblock, which checks consensus only: the way a miner that takes
nonstandard transactions puts them in a block. Test lengths (59 bytes) keep the searches short; the derivation test
proves the locks are upstream's own key generation, at the real lengths too.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_highsec.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, sats  # noqa: E402
from pqwallet import derive, slipstream  # noqa: E402
from pqwallet import node as nodemod  # noqa: E402
from pqwallet.engine import Wallet, WalletError  # noqa: E402
from qsb2 import legacy_four  # noqa: E402

PASS = 'mot-de-passe-test'


def wait(pred, timeout=120, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout')


class FakeSlipstream:
    """POST /api/transactions {"tx_hex"}: kept for the test's miner. fail=True answers 503."""

    def __init__(self):
        self.txs, self.fail = [], False
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n))
                if self.path != '/api/transactions' or outer.fail:
                    self.send_response(503)
                    self.end_headers()
                    self.wfile.write(b'{"message": "service unavailable"}')
                    return
                outer.txs.append(body['tx_hex'])
                data = json.dumps({'message': 'Transaction submitted', 'status': 'accepted'}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.srv.server_address[1]}'


class Derivation(unittest.TestCase):
    def test_same_draws_as_upstream(self):
        """derive_legacy_lock = qsb2.legacy_four.Lock.generate fed with the phrase's stream, at 124 and test lengths."""
        root = derive.root_key(bytes(range(64)))
        for network, idx, test in [('main', 0, False), ('main', 7, False), ('regtest', 1, True)]:
            mine = derive.derive_legacy_lock(root, network, idx, test=test)
            st = derive.Stream(derive.legacy_key(root, network + ('-test' if test else ''), 124, idx))

            class R:
                def shuffle(self, x):
                    st.shuffle(x)
            with mock.patch.object(legacy_four.secrets, 'randbelow', st.randbelow), \
                    mock.patch.object(legacy_four.secrets, 'SystemRandom', R), \
                    mock.patch.object(legacy_four.os, 'urandom', st.read):
                up = legacy_four.Lock.level(124, (59,) * 4 if test else None)
            self.assertEqual(up.script, mine.script)
            self.assertEqual((up.key, up.x, up.s), (mine.key, mine.x, mine.s))
        lock = derive.derive_legacy_lock(root, 'main', 0)
        f = derive.legacy_public_info(lock)['figures']
        self.assertEqual((f['forgery_log2'], f['signer_log2'], f['lengths']), (124.0, 28.71, [56, 56, 56, 56]))

    def test_frozen_vector(self):
        root = derive.root_key(bytes(range(64)))
        h = derive.legacy_public_info(derive.derive_legacy_lock(root, 'main', 0))['script_sha256']
        self.assertEqual(h, VECTOR_MAIN_0)

    def test_never_test_lengths_on_mainnet(self):
        with self.assertRaises(ValueError):
            derive.derive_legacy_lock(derive.root_key(bytes(64)), 'main', 0, test=True)


VECTOR_MAIN_0 = 'b2dc8d43c8b2a989b579c03d7ebb618750fcf0de97d0421b795d8852cd981352'   # frozen


class HighSec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = Regtest()                       # mainnet relay rules: nonstandard transactions refused
        cls.slip = FakeSlipstream()
        cls.env = mock.patch.dict(os.environ, {'PQSB_SLIPSTREAM_URL': cls.slip.url})
        cls.env.start()
        cls.old_watch = nodemod.WATCH_WALLET
        nodemod.WATCH_WALLET = 'watch-highsec'
        cls.dir = tempfile.mkdtemp(prefix='pqsb-hs-')
        cls.w = Wallet(cls.dir, cls.rt.node, level=64, test_limits=True)
        tok, cls.words = cls.w.new_words()
        cls.w.create(PASS, token=tok)

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        nodemod.WATCH_WALLET = cls.old_watch
        cls.slip.srv.shutdown()
        cls.rt.stop()

    def sync_until(self, pred, timeout=60):
        def p():
            self.w.sync()
            return pred()
        wait(p, timeout)

    def run_plan(self, plan, ok=True):
        self.w.execute(plan['id'], PASS)
        wait(lambda: self.w.job['state'] != 'running', timeout=1800, step=0.3)
        if ok:
            self.assertEqual(self.w.job['state'], 'done', self.w.job.get('error'))
        return self.w.job

    def miner_takes(self, hexes):
        """A block of "the miner": the transactions as handed to it, checked by consensus only."""
        return self.rt.call('generateblock', self.rt.addr, list(hexes))

    def ext(self):
        return self.rt.payer('getnewaddress', '', 'bech32m')

    def test_1_deposit_and_withdraw(self):
        w = self.w
        view = w.legacy_view()
        self.assertTrue(view['enabled'] and view['ready'])
        self.assertEqual(view['service'], self.slip.url)
        r = w.receive_address()
        self.rt.pay(r['address'], 2_000_000)
        self.rt.mine(1)
        self.sync_until(lambda: w.status_of(w.state['vaults'][r['i']]) == 'protected')

        with self.assertRaises(WalletError):
            w.plan_legacy_deposit(amount=5_000, feerate=2)          # below the minimum
        p = w.plan_legacy_deposit(amount=600_000, feerate=2)
        self.assertEqual(p['kind'], 'legacy-fund')
        self.assertEqual(len(p['legs']), 1)
        L = w.state['legacy'][p['legacy']]
        self.assertEqual(p['dest_spk'], L['script'])
        job = self.run_plan(p)
        checks = job['legs'][0]['checks']
        self.assertTrue(checks['model']['ok'] and checks['tamper']['ok'], checks)
        self.assertIsNone(checks['node']['ok'], checks['node'])        # refused by the relay rules only, as on mainnet
        self.assertIn('scriptpubkey', checks['node']['detail'])
        if os.environ.get('PQSB_REQUIRE_VERIFIER'):        # CI: Bitcoin Core's consensus library is built there
            self.assertIs(checks['consensus']['ok'], True)
        self.assertEqual(len(self.slip.txs), 1)
        self.assertEqual(w.legacy_status(L), 'depositing')
        self.assertEqual(w.overview()['balance']['vault124_incoming'], 600_000)
        # the node's mempool never saw it: only the miner can confirm it
        self.assertNotIn(job['legs'][0]['txid'], self.rt.call('getrawmempool'))

        self.miner_takes(self.slip.txs[-1:])
        self.sync_until(lambda: w.legacy_status(L) == 'protected')
        self.assertIsNone(L['pending'])
        self.assertEqual(L['funding']['amount'], 600_000)
        bal = w.overview()['balance']
        self.assertEqual(bal['vault124'], 600_000)
        kinds = [h['kind'] for h in w.history()]
        self.assertIn('deposit124', kinds)
        self.assertNotIn('send', kinds)
        # the next deposit goes to a new lock: a lock is paid once
        self.assertTrue(w.legacy_view()['ready'])
        self.assertNotEqual(w._legacy_unused()[0]['i'], L['i'])

        dest = self.ext()
        p2 = w.plan_legacy_spend(L['i'], dest, feerate=2)
        self.assertEqual(p2['amount'] + p2['fee'], 600_000)
        job = self.run_plan(p2)
        c = job['legs'][0]['checks']
        self.assertTrue(c['model']['ok'] and c['tamper']['ok'], c)
        self.assertIsNone(c['node']['ok'], c['node'])
        self.assertIn('scriptsig-size', c['node']['detail'])
        if os.environ.get('PQSB_REQUIRE_VERIFIER'):
            self.assertIs(c['consensus']['ok'], True)
        self.assertEqual(w.legacy_status(L), 'signed')
        with self.assertRaises(WalletError):
            w.plan_legacy_spend(L['i'], dest, feerate=2)          # never a second signature
        self.miner_takes(self.slip.txs[-1:])
        self.sync_until(lambda: w.legacy_status(L) == 'spent')
        self.assertEqual(sats(self.rt.payer('getreceivedbyaddress', dest, 1)), p2['amount'])
        h = next(x for x in w.history() if x['kind'] == 'withdraw124')
        self.assertEqual(h['amount'], p2['amount'])
        self.assertFalse(h['back'])
        proofs = L['spend']['proofs']['figures']
        self.assertEqual(proofs['level'], 124)
        self.assertEqual(w.overview()['balance']['vault124'], 0)

    def test_2_service_down_then_resubmit_and_back_to_wallet(self):
        w = self.w
        L = w._legacy_unused()[0]
        self.slip.fail = True
        p = w.plan_legacy_deposit(whole=True, feerate=2)
        job = self.run_plan(p, ok=False)
        self.assertEqual(job['state'], 'error')
        self.assertIn('renvoie', job['error'])
        self.assertEqual(w.legacy_status(L), 'depositing')         # kept: it may have left the machine
        raw = w.legacy_tx(L['i'], 'deposit')
        self.slip.fail = False
        w.legacy_resubmit(L['i'], 'deposit')
        self.assertEqual(self.slip.txs[-1], raw)
        self.miner_takes([raw])
        self.sync_until(lambda: w.legacy_status(L) == 'protected')

        p2 = w.plan_legacy_spend(L['i'], '', feerate=2)             # back to a fresh vault of this wallet
        self.assertIsNotNone(p2['dest_vault'])
        self.run_plan(p2)
        self.miner_takes(self.slip.txs[-1:])
        v = w.state['vaults'][p2['dest_vault']]
        self.sync_until(lambda: w.status_of(v) == 'protected')
        self.assertEqual(v['funding']['amount'], p2['amount'])
        h = w.history()
        self.assertTrue(any(x['kind'] == 'withdraw124' and x['back'] for x in h))
        self.assertFalse(any(x['kind'] == 'receive' and x['vault'] == v['i'] for x in h))

    def test_3_restore_finds_the_locks(self):
        nodemod.WATCH_WALLET = 'watch-highsec-restore'
        try:
            w2 = Wallet(tempfile.mkdtemp(prefix='pqsb-hs-r-'), self.rt.node, level=64, test_limits=True)
            w2.create('autre-mot-de-passe', words=self.words, restore=True)
            wait(lambda: w2.restore_job['state'] != 'scanning', timeout=300)
            self.assertEqual(w2.restore_job['state'], 'done', w2.restore_job.get('error'))
            got = [(L['i'], w2.legacy_status(L)) for L in w2.state['legacy']]
            self.assertEqual(got[:2], [(0, 'spent'), (1, 'spent')])
            self.assertTrue(w2._legacy_unused())
            self.assertEqual([L['script'] for L in w2.state['legacy'][:2]],
                             [L['script'] for L in self.w.state['legacy'][:2]])
        finally:
            nodemod.WATCH_WALLET = 'watch-highsec'


@unittest.skipUnless(os.environ.get('PQSB_TEST_L124'), 'PQSB_TEST_L124=1: one real 124-bit withdrawal (minutes)')
class Real124(unittest.TestCase):
    """The real lengths (56 bytes, 2^28.7 tries, forgery 2^124): deposit and withdrawal, as on mainnet."""

    def test_real_124(self):
        rt, slip = Regtest(), FakeSlipstream()
        old = nodemod.WATCH_WALLET
        nodemod.WATCH_WALLET = 'watch-real124'
        try:
            with mock.patch.dict(os.environ, {'PQSB_SLIPSTREAM_URL': slip.url}):
                w = Wallet(tempfile.mkdtemp(prefix='pqsb-124-'), rt.node, level=64)
                tok, _ = w.new_words()
                w.create(PASS, token=tok)
                r = w.receive_address()
                rt.pay(r['address'], 1_000_000)
                rt.mine(1)
                wait(lambda: (w.sync(), w.status_of(w.state['vaults'][r['i']]) == 'protected')[1])
                L = w._legacy_unused()[0]
                self.assertEqual(L['figures']['forgery_log2'], 124.0)
                for plan in (lambda: w.plan_legacy_deposit(whole=True, feerate=2),
                             lambda: w.plan_legacy_spend(L['i'], rt.payer('getnewaddress', '', 'bech32m'), feerate=2)):
                    p = plan()
                    w.execute(p['id'], PASS)
                    wait(lambda: w.job['state'] != 'running', timeout=7200, step=1)
                    self.assertEqual(w.job['state'], 'done', w.job.get('error'))
                    if os.environ.get('PQSB_REQUIRE_VERIFIER'):
                        self.assertIs(w.job['legs'][0]['checks']['consensus']['ok'], True)
                    rt.call('generateblock', rt.addr, slip.txs[-1:])
                    wait(lambda: (w.sync(), w.legacy_status(L) in ('protected', 'spent'))[1])
                self.assertEqual(w.legacy_status(L), 'spent')
                f = L['spend']['proofs']['figures']
                print(f"\n124 bits: {f['tries']:,} essais en {f['seconds']} s ({f['solver']}), {f['vsize']} octets")
        finally:
            nodemod.WATCH_WALLET = old
            slip.srv.shutdown()
            rt.stop()


class Service(unittest.TestCase):
    def test_errors_are_readable(self):
        s = FakeSlipstream()
        s.fail = True
        with mock.patch.dict(os.environ, {'PQSB_SLIPSTREAM_URL': s.url}):
            with self.assertRaises(slipstream.SubmitError) as e:
                slipstream.submit('00')
            self.assertIn('service unavailable', str(e.exception))
            s.fail = False
            self.assertEqual(slipstream.submit('00')['code'], 200)
        with mock.patch.dict(os.environ, {'PQSB_SLIPSTREAM_URL': 'http://127.0.0.1:9'}):
            with self.assertRaises(slipstream.SubmitError) as e:
                slipstream.submit('00')
            self.assertIn('injoignable', str(e.exception))
        s.srv.shutdown()


if __name__ == '__main__':
    unittest.main()
