"""A GPU build that fails at its first launch (no driver, card taken...): the send goes on with the CPU build, and
says so. The GPU itself is not tested here (no card): its hits would be checked again in Python like any other.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_gpu_fallback.py
"""
import os
import stat
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest  # noqa: E402
from pqwallet.engine import Wallet, pick_solver  # noqa: E402
import pqwallet.node as nodemod  # noqa: E402


class GPUFallback(unittest.TestCase):
    def test_broken_gpu(self):
        d = tempfile.mkdtemp()
        fake = os.path.join(d, 'search')            # the CUDA build's name
        with open(fake, 'w') as f:
            f.write('#!/bin/sh\necho "CUDA driver version is insufficient" >&2\nexit 3\n')
        os.chmod(fake, stat.S_IRWXU)
        rt = Regtest()
        nodemod.WATCH_WALLET = 'watch-gpu'
        try:
            w = Wallet(tempfile.mkdtemp(), rt.node, level=72, solver_path=fake)
            tok, _ = w.new_words()
            w.create('mot-de-passe-test', token=tok)
            r = w.receive_address()
            rt.pay(r['address'], 200_000)
            rt.mine(1)
            end = time.time() + 30
            while not w.spendable() and time.time() < end:
                w.sync()
                time.sleep(0.3)
            p = w.plan(rt.payer('getnewaddress'), amount=50_000, feerate=2)
            w.execute(p['id'], 'mot-de-passe-test')
            end = time.time() + 600
            while w.job['state'] == 'running' and time.time() < end:
                time.sleep(0.3)
            leg = w.job['legs'][0]
            self.assertEqual(w.job['state'], 'done', w.job.get('error'))
            self.assertIn('insufficient', leg['gpu_error'])
            self.assertTrue(leg['solver'].endswith('_cpu'))
            self.assertIn(leg['txid'], rt.call('getrawmempool'))
        finally:
            nodemod.WATCH_WALLET = 'ristretto-watch'
            rt.stop()

    def test_no_card_no_cuda(self):
        # without an NVIDIA device the CUDA build is never chosen, even if present
        self.assertFalse(pick_solver().endswith('/search'))


if __name__ == '__main__':
    unittest.main()
