"""Unit tests: the phrase, the frozen derivation, the sealed phrase, the sizes. python3 -m unittest tests/test_unit.py"""
import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
from pqwallet import bip39, derive, vaultcrypt  # noqa: E402
from qsb2 import p2wsh_pins, script  # noqa: E402
from qsb2.tx import script_of_address  # noqa: E402

ZERO24 = bip39.from_entropy(bytes(32))


class Bip39(unittest.TestCase):
    def test_official_vectors(self):
        self.assertEqual(bip39.from_entropy(bytes(16)), ' '.join(['abandon'] * 11 + ['about']))
        self.assertEqual(ZERO24, ' '.join(['abandon'] * 23 + ['art']))
        self.assertEqual(bip39.to_seed(ZERO24, 'TREZOR').hex(),
                         'bda85446c68413707090a52022edd26a1c9462295029f2e60cd7c4f2bbd3097170af7a4d73245cafa9c3cca8d561a7c3de6f5d4a10be8ed2a5e608d68f92fcc8')

    def test_generate_and_checksum(self):
        for _ in range(50):
            m = bip39.generate(24)
            self.assertEqual(len(m.split()), 24)
            self.assertTrue(bip39.is_valid(m))
        self.assertFalse(bip39.is_valid(ZERO24.replace('art', 'abandon')))
        with self.assertRaises(bip39.InvalidMnemonic):
            bip39.to_entropy('abandon ' * 23 + 'notaword')
        self.assertTrue(bip39.is_valid('  ' + ZERO24.upper().replace(' ', '   ') + '\n'))


class Derivation(unittest.TestCase):
    """Frozen: a change here would make existing phrases restore other vaults."""
    VECTORS = [
        ('main', 80, 0, 'bc1qnxhvd4289uwa075559dzsfpu8vq5dhsflw38n0shyv7qpkp50c5s50v82f'),
        ('main', 80, 1, 'bc1qdth2l56detr3894g48qsl9u62cd3ygvtq2xug0ww24s8q49ayp8ssmrrdt'),
        ('regtest', 80, 0, 'bcrt1qe6aqts0s89ayceqcy46p9qkkc4sc04nspwxzlchhqmdftjzfh7ys8ldn8s'),
        ('main', 64, 0, 'bc1q32vv8j3vevdcnffkd07mnnngmd5xmjn6c87vxrk8kkhugc3zvprsd7dmd6'),
    ]

    def setUp(self):
        self.root = derive.root_key(bip39.to_seed(ZERO24))

    def test_vectors(self):
        for net, level, i, addr in self.VECTORS:
            self.assertEqual(derive.public_info(derive.derive_lock(self.root, net, level, i), net)['address'], addr)

    def test_same_shape_as_upstream(self):
        for level in p2wsh_pins.LEVELS:
            mine, ref = derive.derive_lock(self.root, 'main', level, 3), p2wsh_pins.PinLock.level(level)
            self.assertEqual((len(mine.script), mine.ops(), mine.n, mine.h, mine.k, mine.D),
                             (len(ref.script), ref.ops(), ref.n, ref.h, ref.k, ref.D))
            self.assertAlmostEqual(mine.owner_tries(), ref.owner_tries(), delta=ref.owner_tries() * 1e-9)
            self.assertLessEqual(mine.ops(), 201)

    def test_distinct_and_independent(self):
        locks = [derive.derive_lock(self.root, 'main', 80, i) for i in range(5)]
        self.assertEqual(len({l.script for l in locks}), 5)
        coms = [c for l in locks for c in l.coms]
        self.assertEqual(len(set(coms)), len(coms))
        other = derive.root_key(bip39.to_seed(ZERO24, 'x'))
        self.assertNotEqual(derive.derive_lock(other, 'main', 80, 0).script, locks[0].script)
        self.assertNotEqual(derive.derive_lock(self.root, 'regtest', 80, 0).script, locks[0].script)

    def test_test_limits_never_on_mainnet(self):
        with self.assertRaises(ValueError):
            derive.derive_lock(self.root, 'main', 64, 0, test=True)

    def test_stream_uniform(self):
        s = derive.Stream(b'k')
        counts = [0] * 6
        for _ in range(60000):
            counts[s.randbelow(6)] += 1
        self.assertTrue(all(9000 < c < 11000 for c in counts))
        x = list(range(10))
        s.shuffle(x)
        self.assertEqual(sorted(x), list(range(10)))

    def test_spend_vsize_matches_upstream(self):
        lock = derive.derive_lock(self.root, 'main', 80, 0)
        w = derive.witness_bytes(lock)
        for addr in ('bc1qnxhvd4289uwa075559dzsfpu8vq5dhsflw38n0shyv7qpkp50c5s50v82f',
                     'bc1q32vv8j3vevdcnffkd07mnnngmd5xmjn6c87vxrk8kkhugc3zvprsd7dmd6'):
            spk = script_of_address(addr, 'main')
            self.assertEqual(derive.spend_vsize(w, [spk]), lock.spend_vsize(spk))
        p2wpkh = b'\x00\x14' + bytes(20)
        self.assertEqual(derive.spend_vsize(w, [p2wpkh]), lock.spend_vsize(p2wpkh))
        self.assertEqual(derive.spend_vsize(w, [p2wpkh, b'\x00\x20' + bytes(32)]) - derive.spend_vsize(w, [p2wpkh]), 43)


class Sealed(unittest.TestCase):
    def test_roundtrip(self):
        box = vaultcrypt.seal({'words': ZERO24}, 'un bon mot de passe')
        self.assertNotIn('abandon', str(box))
        self.assertEqual(vaultcrypt.open_sealed(box, 'un bon mot de passe')['words'], ZERO24)
        with self.assertRaises(vaultcrypt.BadPassword):
            vaultcrypt.open_sealed(box, 'un bon mot de passE')
        with self.assertRaises(ValueError):
            vaultcrypt.seal({'words': ZERO24}, 'court')

    def test_tamper(self):
        import base64
        box = vaultcrypt.seal({'words': ZERO24}, 'un bon mot de passe')
        ct = bytearray(base64.b64decode(box['ct']))
        ct[3] ^= 1
        box['ct'] = base64.b64encode(bytes(ct)).decode()
        with self.assertRaises(vaultcrypt.BadPassword):
            vaultcrypt.open_sealed(box, 'un bon mot de passe')


class MainnetGuards(unittest.TestCase):
    """On mainnet the wallet never guesses a fee and never plans without Bitcoin Core's consensus library."""

    def wallet(self, verifier):
        import tempfile
        from pqwallet import engine
        from qsb2 import check

        class StubNode:
            def feerates(self):
                return {'rapide': None, 'normal': None, 'eco': None}
        w = engine.Wallet(tempfile.mkdtemp(), StubNode(), solver_path='')
        root = derive.root_key(bip39.to_seed(ZERO24))
        lock = derive.derive_lock(root, 'main', 80, 0)
        v = {'i': 0, 'level': 80, 'role': 'receive', 'seen': True, **derive.public_info(lock, 'main'),
             'funding': {'txid': '11' * 32, 'vout': 0, 'amount': 100_000, 'confs': 3, 'height': 1, 'time': 1}, 'extra': []}
        w.state = {'network': 'main', 'test_limits': False, 'settings': {'level': 80, 'fee': 'normal'}, 'vaults': [v]}
        self._old = check.VERIFIER
        check.VERIFIER = '/bin/sh' if verifier else '/nonexistent'
        self.addCleanup(lambda: setattr(check, 'VERIFIER', self._old))
        return w

    def test_no_fee_guess(self):
        from pqwallet.engine import WalletError
        w = self.wallet(verifier=True)
        with self.assertRaisesRegex(WalletError, 'estimation'):
            w.plan('bc1q32vv8j3vevdcnffkd07mnnngmd5xmjn6c87vxrk8kkhugc3zvprsd7dmd6', amount=10_000)
        p = w.plan('bc1q32vv8j3vevdcnffkd07mnnngmd5xmjn6c87vxrk8kkhugc3zvprsd7dmd6', amount=10_000, feerate=4)
        self.assertEqual(p['legs'][0]['vault'], 0)

    def test_no_verifier(self):
        from pqwallet.engine import WalletError
        w = self.wallet(verifier=False)
        with self.assertRaisesRegex(WalletError, 'vérificateur'):
            w.plan('bc1q32vv8j3vevdcnffkd07mnnngmd5xmjn6c87vxrk8kkhugc3zvprsd7dmd6', amount=10_000, feerate=4)

    def test_own_address_refused(self):
        from pqwallet.engine import WalletError
        w = self.wallet(verifier=True)
        with self.assertRaisesRegex(WalletError, 'adresse de ce wallet'):
            w.plan(w.state['vaults'][0]['address'], amount=10_000, feerate=4)


if __name__ == '__main__':
    unittest.main()
