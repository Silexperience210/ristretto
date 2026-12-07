"""Speeding up a send stuck at a low fee, by its change (CPFP), on regtest: in a full wallet and with an offline signer.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_cpfp.py
"""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, sats  # noqa: E402
from pqwallet.engine import Wallet, WalletError  # noqa: E402
import pqwallet.node as nodemod  # noqa: E402

PASS = 'mot-de-passe-test'


def wait(pred, timeout=120, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout')


class CPFP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = Regtest()

    @classmethod
    def tearDownClass(cls):
        nodemod.WATCH_WALLET = 'ristretto-watch'
        cls.rt.stop()

    def package_rate(self, child):
        e = self.rt.call('getmempoolentry', child)
        return sats(e['fees']['ancestor']) / e['ancestorsize']

    def test_hot(self):
        nodemod.WATCH_WALLET = 'watch-cpfp-hot'
        w = Wallet(tempfile.mkdtemp(), self.rt.node, level=72)
        tok, _ = w.new_words()
        w.create(PASS, token=tok)
        r = w.receive_address()
        self.rt.pay(r['address'], 300_000)
        self.rt.mine(1)
        wait(lambda: (w.sync() or True) and len(w.spendable()) == 1, 30)
        v = w.spendable()[0]
        p = w.plan(self.rt.payer('getnewaddress'), amount=100_000, feerate=1)       # too low, say
        w.execute(p['id'], PASS)
        wait(lambda: w.job['state'] != 'running', 600)
        self.assertEqual(w.job['state'], 'done', w.job.get('error'))
        parent = w.job['legs'][0]['txid']
        wait(lambda: (w.sync() or True) and w.status_of(v) == 'spending', 30)
        self.assertLess(self.package_rate(parent), 1.5)
        b = w.plan_bump(v['i'], 20)
        self.assertGreaterEqual(b['package_rate'], 19.99)
        w.execute(b['id'], PASS)
        wait(lambda: w.job['state'] != 'running', 600)
        self.assertEqual(w.job['state'], 'done', w.job.get('error'))
        child = w.job['legs'][0]['txid']
        self.assertIn(child, self.rt.call('getrawmempool'))
        self.assertGreaterEqual(self.package_rate(child), 19.9)
        with self.assertRaises(WalletError):                 # the change is spent: nothing left to bump with
            w.plan_bump(v['i'], 40)
        self.rt.mine(1)
        w.sync()
        self.assertEqual(self.rt.call('getrawmempool'), [])
        kinds = [h['kind'] for h in w.overview()['history']]
        self.assertIn('bump', kinds)
        dest = w.state['vaults'][b['dest_vault']]
        wait(lambda: (w.sync() or True) and w.status_of(dest) == 'protected', 30)
        self.assertEqual(dest['funding']['amount'], b['amount'])
        with self.assertRaises(WalletError):                 # confirmed: no speed-up
            w.plan_bump(v['i'], 40)

    def test_offline(self):
        nodemod.WATCH_WALLET = 'watch-cpfp-off'
        signer = Wallet(tempfile.mkdtemp(), None, level=72)
        tok, _ = signer.new_words()
        signer.create_signer(PASS, 'regtest', token=tok)
        w = Wallet(tempfile.mkdtemp(), self.rt.node, level=72)
        w.create_watch(json.loads(json.dumps(signer.export_pack())))
        wait(lambda: w.restore_job['state'] == 'done')
        r = w.receive_address()
        self.rt.pay(r['address'], 250_000)
        self.rt.mine(1)
        wait(lambda: (w.sync() or True) and len(w.spendable()) == 1, 30)
        v = w.spendable()[0]

        def through_signer(plan):
            req = json.loads(json.dumps(w.export_request(plan['id'])))
            signer.sign_request(req, PASS)
            wait(lambda: signer.job['state'] != 'running', 600)
            self.assertEqual(signer.job['state'], 'done', signer.job.get('error'))
            return w.import_signed(json.loads(json.dumps(signer.signed_result)))

        out = through_signer(w.plan(self.rt.payer('getnewaddress'), amount=80_000, feerate=1))
        self.assertTrue(out['legs'][0]['broadcast'])
        wait(lambda: (w.sync() or True) and w.status_of(v) == 'spending', 30)
        out = through_signer(w.plan_bump(v['i'], 15))
        self.assertTrue(out['legs'][0]['broadcast'], out)
        self.assertGreaterEqual(self.package_rate(out['legs'][0]['txid']), 14.9)
        self.rt.mine(1)
        w.sync()
        self.assertEqual(self.rt.call('getrawmempool'), [])


if __name__ == '__main__':
    unittest.main()
