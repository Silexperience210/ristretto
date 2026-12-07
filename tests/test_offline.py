"""Offline signing on regtest: a signer with no node, a read-only wallet on the node, files between them (as JSON,
as on a USB key), and the lies a compromised Umbrel or a tampered file could carry.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_offline.py
"""
import copy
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
from qsb2.tx import parse_tx, Tx, Input, script_of_address  # noqa: E402

PASS = 'mot-de-passe-test'


def wait(pred, timeout=120, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout')


def usb(obj):
    """Through a file and back."""
    return json.loads(json.dumps(obj))


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = Regtest()
        nodemod.WATCH_WALLET = 'watch-offline'
        cls.signer_dir = tempfile.mkdtemp(prefix='signer-')
        cls.watch_dir = tempfile.mkdtemp(prefix='umbrel-')
        cls.signer = Wallet(cls.signer_dir, None, level=72)
        tok, cls.words = cls.signer.new_words()
        cls.signer.create_signer(PASS, 'regtest', token=tok)
        cls.watch = Wallet(cls.watch_dir, cls.rt.node, level=72)
        cls.watch.create_watch(usb(cls.signer.export_pack()))
        wait(lambda: cls.watch.restore_job['state'] == 'done')

    @classmethod
    def tearDownClass(cls):
        nodemod.WATCH_WALLET = 'ristretto-watch'
        cls.rt.stop()

    def fund(self, amount):
        r = self.watch.receive_address()
        self.rt.pay(r['address'], amount)
        self.rt.mine(1)
        v = self.watch.state['vaults'][r['i']]
        wait(lambda: (self.watch.sync() or True) and self.watch.status_of(v) == 'protected', 30)
        return v

    def request(self, amount):
        p = self.watch.plan(self.rt.payer('getnewaddress'), amount=amount, feerate=3)
        return usb(self.watch.export_request(p['id']))

    def sign(self, req):
        self.signer.sign_request(req, PASS)
        wait(lambda: self.signer.job['state'] != 'running', 600)
        self.assertEqual(self.signer.job['state'], 'done', self.signer.job.get('error'))
        return usb(self.signer.signed_result)

    def test_1_no_secret_on_umbrel(self):
        self.assertNotIn('secret.json', os.listdir(self.watch_dir))
        self.assertIn('secret.json', os.listdir(self.signer_dir))
        self.assertEqual(self.watch.mode, 'watch')
        with self.assertRaises(WalletError):
            self.watch.reveal_words(PASS)
        self.assertIsNone(self.signer.node)

    def test_2_send_with_change(self):
        v = self.fund(300_000)
        req = self.request(120_000)
        summary = self.signer.inspect_request(req)
        self.assertEqual(summary['amount'], 120_000)
        self.assertIsNotNone(summary['legs'][0]['change'])
        signed = self.sign(req)
        known_before = len(self.watch.state['vaults'])
        out = self.watch.import_signed(signed)
        self.assertTrue(out['legs'][0]['broadcast'], out)
        for k in ('model', 'relay', 'tamper', 'node'):
            self.assertTrue(out['legs'][0]['checks'][k]['ok'], k)
        self.rt.mine(1)
        wait(lambda: (self.watch.sync() or True) and self.watch.status_of(v) == 'spent', 30)
        ch = self.watch.state['vaults'][req['legs'][0]['change']['i']]
        wait(lambda: (self.watch.sync() or True) and self.watch.status_of(ch) == 'protected', 30)
        self.assertGreaterEqual(len(self.watch.state['vaults']), known_before)
        # the same request again: the very same transaction, no second signature
        again = self.sign(req)
        self.assertEqual(again['legs'][0]['hex'], signed['legs'][0]['hex'])

    def test_3_signer_refuses_lies(self):
        self.fund(200_000)
        req = self.request(50_000)
        leg = req['legs'][0]

        def refused(mutate, match):
            r = copy.deepcopy(req)
            mutate(r)
            with self.assertRaisesRegex(WalletError, match):
                self.signer.inspect_request(r)

        # a wrong amount for the vault's coins
        def amount(r):
            r['legs'][0]['funding']['amount'] += 1000
            r['legs'][0]['amount'] += 1000
        refused(amount, 'montant faux')
        # another funding transaction, that would claim more
        def fake(r):
            t = parse_tx(bytes.fromhex(r['legs'][0]['funding_hex']))
            t.outputs = [(t.outputs[i][0] + (10_000 if t.outputs[i][1].hex() == self.signer.state['vaults'][leg['vault']]['spk'] else 0), t.outputs[i][1]) for i in range(len(t.outputs))]
            r['legs'][0]['funding_hex'] = t.serialize().hex()
        refused(fake, 'identifiant')
        # the change to someone else
        def thief(r):
            a = self.rt.payer('getnewaddress')
            r['legs'][0]['change']['spk'] = script_of_address(a, 'regtest').hex()
        refused(thief, 'monnaie ne revient pas')
        # the address shown is not the script paid
        def shown(r):
            r['to'] = self.rt.payer('getnewaddress')
        refused(shown, 'affichée')
        # another wallet
        def other(r):
            r['fingerprint'] = '00000000'
        refused(other, 'autre wallet')
        # the honest one passes
        self.assertEqual(self.signer.inspect_request(req)['amount'], 50_000)

    def test_4_never_twice(self):
        self.fund(150_000)
        req = self.request(40_000)
        self.sign(req)
        r2 = copy.deepcopy(req)
        r2['legs'][0]['amount'] -= 1000
        r2['legs'][0]['fee'] += 1000
        with self.assertRaisesRegex(WalletError, 'jamais une seconde fois'):
            self.signer.inspect_request(r2)
        # while it waits for its signature, the Umbrel never plans that vault again
        v = self.watch.state['vaults'][req['legs'][0]['vault']]
        self.assertEqual(self.watch.status_of(v), 'requested')
        self.assertNotIn(v, self.watch.spendable())
        self.assertEqual(self.watch.request_file(req['id'])['legs'][0]['funding_hex'], req['legs'][0]['funding_hex'])
        # cancelled: plannable again; the signer refuses any other transaction for it, and gives the same one back
        self.watch.cancel_request(req['id'])
        self.assertEqual(self.watch.status_of(v), 'protected')
        p = self.watch.plan(self.rt.payer('getnewaddress'), amount=30_000, feerate=3)
        self.assertEqual(p['legs'][0]['vault'], v['i'])
        r3 = usb(self.watch.export_request(p['id']))
        with self.assertRaisesRegex(WalletError, 'jamais une seconde fois'):
            self.signer.inspect_request(r3)
        self.watch.cancel_request(r3['id'])
        self.watch.state['requests'][req['id']]['state'] = 'waiting'      # the user finds the first request again
        v['requested'] = req['id']
        again = self.sign(req)
        out = self.watch.import_signed(again)
        self.assertTrue(out['legs'][0]['broadcast'])
        self.rt.mine(1)

    def test_5_umbrel_refuses_tampered_files(self):
        self.fund(180_000)
        req = self.request(60_000)
        signed = self.sign(req)
        bad = copy.deepcopy(signed)
        t = parse_tx(bytes.fromhex(bad['legs'][0]['hex']))
        t.outputs[0] = (t.outputs[0][0] - 1, t.outputs[0][1])
        bad['legs'][0]['hex'] = t.serialize().hex()
        with self.assertRaisesRegex(WalletError, 'pas celle demandée'):
            self.watch.import_signed(bad)
        unknown = copy.deepcopy(signed)
        unknown['request'] = 'nope'
        with self.assertRaisesRegex(WalletError, 'aucune demande'):
            self.watch.import_signed(unknown)
        self.assertNotIn(t.txid(), self.rt.call('getrawmempool'))
        out = self.watch.import_signed(signed)
        self.assertTrue(out['legs'][0]['broadcast'])
        self.rt.mine(1)

    def test_6_second_umbrel_finds_everything(self):
        self.rt.mine(1)
        self.watch.sync()
        d = tempfile.mkdtemp()
        nodemod.WATCH_WALLET = 'watch-offline-2'
        try:
            w2 = Wallet(d, self.rt.node, level=72)
            w2.create_watch(usb(self.signer.export_pack()))
            wait(lambda: w2.restore_job['state'] == 'done')
            self.assertEqual(w2.overview()['balance'], self.watch.overview()['balance'])
        finally:
            nodemod.WATCH_WALLET = 'watch-offline'


if __name__ == '__main__':
    unittest.main()
