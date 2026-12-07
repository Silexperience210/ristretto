"""The quantum exposure audit and the migration, on regtest, against a wallet holding every kind of coin.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_audit.py
"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, sats  # noqa: E402
from pqwallet.engine import Wallet, WalletError  # noqa: E402
from pqwallet import audit as auditmod  # noqa: E402
import pqwallet.node as nodemod  # noqa: E402

PASS = 'mot-de-passe-test'


def wait(pred, timeout=120, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout')


class AuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rt = cls.rt = Regtest()
        rt.call('createwallet', 'victim')
        v = lambda m, *a: rt.call(m, *a, wallet='victim')
        cls.v = staticmethod(v)
        cls.addr = {k: v('getnewaddress', '', t) for k, t in
                    (('legacy', 'legacy'), ('nested', 'p2sh-segwit'), ('reused', 'bech32'), ('tr', 'bech32m'),
                     ('fresh', 'bech32'))}
        for k, amount in (('legacy', 100_000), ('nested', 150_000), ('reused', 200_000), ('reused', 210_000),
                          ('tr', 300_000), ('fresh', 50_000)):
            rt.pay(cls.addr[k], amount)
        rt.mine(1)
        # spend one of the two coins of the reused address: its public key is now on chain
        u = [x for x in v('listunspent') if x['address'] == cls.addr['reused'] and sats(x['amount']) == 200_000][0]
        v('send', [{rt.addr: 0.0019}], None, 'unset', 2,
          {'inputs': [{'txid': u['txid'], 'vout': u['vout']}], 'add_inputs': False, 'change_address': rt.addr})
        rt.mine(1)
        # an old-style P2PK output (as the coinbases of 2009-2010), to a key of the victim
        cls.pk = v('getaddressinfo', v('getnewaddress', '', 'bech32'))['pubkey']
        rt.call('generatetodescriptor', 1, f'pk({cls.pk})')
        rt.mine(101)
        cls.descs = '\n'.join(d['desc'] for d in v('listdescriptors')['descriptors']) + f'\npk({cls.pk})'
        nodemod.WATCH_WALLET = 'watch-audit'
        cls.w = Wallet(tempfile.mkdtemp(), rt.node, level=72)
        tok, _ = cls.w.new_words()
        cls.w.create(PASS, token=tok)

    @classmethod
    def tearDownClass(cls):
        nodemod.WATCH_WALLET = 'ristretto-watch'
        cls.rt.stop()

    def run_audit(self, text, full):
        self.w.audit_start(text, full=full)
        wait(lambda: self.w.audit.state['state'] in ('done', 'error'))
        self.assertEqual(self.w.audit.state['state'], 'done', self.w.audit.state.get('error'))
        return {c['address'] or c['spk']: c for c in self.w.audit.state['coins']}, self.w.audit.state['summary']

    def test_1_quick(self):
        coins, summary = self.run_audit(self.descs, full=False)
        by = lambda a: [c for c in self.w.audit.state['coins'] if c['address'] == a]
        self.assertTrue(by(self.addr['tr'])[0]['exposed'])
        self.assertEqual(by(self.addr['tr'])[0]['kind'], 'tr')
        pk = [c for c in self.w.audit.state['coins'] if c['kind'] == 'pk']
        self.assertEqual(len(pk), 1)
        self.assertTrue(pk[0]['exposed'])
        for k in ('legacy', 'nested', 'reused', 'fresh'):
            self.assertIsNone(by(self.addr[k])[0]['exposed'], k)      # quick: hidden keys are "to check"
        self.assertEqual(by(self.addr['legacy'])[0]['kind'], 'pkh')
        self.assertEqual(by(self.addr['nested'])[0]['kind'], 'sh-wpkh')
        self.assertEqual(summary['exposed']['count'], 2)

    def test_2_full_finds_the_reused_address(self):
        coins, summary = self.run_audit(self.descs, full=True)
        by = lambda a: [c for c in self.w.audit.state['coins'] if c['address'] == a]
        reused = by(self.addr['reused'])
        self.assertEqual([c['amount'] for c in reused], [210_000])
        self.assertTrue(reused[0]['exposed'])
        self.assertIn('déjà servi', reused[0]['reason'])
        for k in ('legacy', 'nested', 'fresh'):
            self.assertIs(by(self.addr[k])[0]['exposed'], False, k)
        self.assertEqual(summary['exposed']['count'], 3)
        self.assertTrue(summary['full'])

    def test_3_plain_tpub(self):
        d = [x['desc'] for x in self.v('listdescriptors')['descriptors'] if x['desc'].startswith('tr(') and not x['internal']][0]
        tpub = d.split(']')[1].split('/')[0]
        self.assertTrue(tpub.startswith('tpub'))
        coins, summary = self.run_audit(tpub, full=False)
        self.assertIn(self.addr['tr'], coins)
        self.assertEqual(coins[self.addr['tr']]['kind'], 'tr')
        with self.assertRaises(WalletError):
            self.w.audit_start('xpub6CUGRUonZSQ4TWtTMmzXdrXDtypWKiKrhko4egpiMZbpiaQL2jkwSB1icqYh2cfDfVxdx4df189oLKnC5fSwqPfgyP3hooxujYzAu3fDVmz')

    def test_4_migration(self):
        self.run_audit(self.descs, full=True)
        st = self.w.audit.state
        chosen = [f'{c["txid"]}:{c["vout"]}' for c in st['coins'] if c['exposed'] and c['kind'] != 'pk']
        self.assertEqual(len(chosen), 2)
        mig = self.w.audit_psbt(chosen, feerate=3)
        self.assertEqual(mig['amount'], 510_000 - mig['fee'])
        vault = self.w.state['vaults'][mig['vault']]
        self.assertEqual(vault['role'], 'migration')
        # a signature missing: refused
        with self.assertRaises(WalletError):
            self.w.audit_finalize(mig['psbt'])
        # a PSBT that pays elsewhere: refused, even fully signed
        other = self.rt.call('createpsbt', mig['inputs'], [{self.rt.addr: 0.005}])
        other = self.rt.call('utxoupdatepsbt', other)
        bad = self.v('walletprocesspsbt', other)['psbt']
        with self.assertRaisesRegex(WalletError, 'ne paie pas exactement|pas celles'):
            self.w.audit_finalize(bad)
        # signed by the coins' wallet, as Sparrow or a hardware wallet would
        signed = self.v('walletprocesspsbt', mig['psbt'])
        self.assertTrue(signed['complete'])
        out = self.w.audit_finalize(signed['psbt'])
        self.assertIn(out['txid'], self.rt.call('getrawmempool'))
        tx = self.rt.call('getrawtransaction', out['txid'], True)
        self.assertLessEqual(tx['vsize'], mig['vsize'])
        self.rt.mine(1)
        wait(lambda: (self.w.sync() or True) and self.w.status_of(vault) == 'protected', 30)
        self.assertEqual(vault['funding']['amount'], mig['amount'])
        # and the vault spends like any other
        p = self.w.plan(self.rt.addr, amount=100_000, feerate=2)
        self.w.execute(p['id'], PASS)
        wait(lambda: self.w.job['state'] != 'running', 600)
        self.assertEqual(self.w.job['state'], 'done', self.w.job.get('error'))

    def test_5_bad_input(self):
        for text in ('', 'bonjour', 'xpubAAAA', 'wpkh(nope)'):
            with self.assertRaises(WalletError):
                self.w.audit_start(text)


if __name__ == '__main__':
    unittest.main()
