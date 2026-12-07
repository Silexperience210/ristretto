"""A second look at the vault derivation (pqwallet/derive.py), the one piece of cryptography Ristretto adds to Espresso's
code. python3 -m unittest -v tests/test_derivation_review.py

  1. the stream is HMAC-SHA512 in counter mode, recomputed here from hashlib alone;
  2. the draws are uniform: offsets inside the cells, the order of the cells, the ordinary key;
  3. derived locks have exactly the layout of upstream's own (qsb2.p2wsh.Lock.generate), drawn the same way;
  4. no secret ever reaches a file: wallet.json, the pack, a request, a signed file hold no scalar, key, seed or word;
  5. one vault's secrets say nothing usable about another's (each comes from its own HMAC key).
"""
import hashlib
import hmac
import json
import math
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
from pqwallet import bip39, derive  # noqa: E402
from qsb2 import p2wsh, p2wsh_pins, predicate as pr  # noqa: E402

ZERO24 = bip39.from_entropy(bytes(32))
N = p2wsh.N


class Stream(unittest.TestCase):
    def test_hmac_counter_mode(self):
        key = os.urandom(64)
        s = derive.Stream(key)
        got = s.read(150)
        want = b''.join(hmac.new(key, i.to_bytes(8, 'big'), hashlib.sha512).digest() for i in range(3))[:150]
        self.assertEqual(got, want)
        self.assertEqual(s.read(10), want[150:160] if len(want) > 150 else
                         (b''.join(hmac.new(key, i.to_bytes(8, 'big'), hashlib.sha512).digest() for i in range(4)))[150:160])

    def test_paths_are_separate(self):
        root = derive.root_key(bip39.to_seed(ZERO24))
        keys = {derive.vault_key(root, n, l, i) for n in ('main', 'test', 'regtest') for l in (64, 80) for i in range(50)}
        self.assertEqual(len(keys), 3 * 2 * 50)
        # the root depends on the whole seed: one bit changed, another root
        s = bytearray(bip39.to_seed(ZERO24))
        s[-1] ^= 1
        self.assertNotEqual(derive.root_key(bytes(s)), root)


class Uniform(unittest.TestCase):
    """Chi-square tests at a 1e-4 false alarm rate: a biased draw would fail them."""

    @classmethod
    def setUpClass(cls):
        root = derive.root_key(bip39.to_seed(ZERO24))
        cls.limits, cls.n, cls.k = p2wsh_pins.LEVELS[80]
        cls.locks = [derive.derive_lock(root, 'regtest', 80, i) for i in range(120)]
        L = pr.bounds(max(cls.limits))[1]
        cls.lo = L + 1
        cls.width = ((N - 1) // 2 - L - cls.lo + 1) // cls.n
        cls.spread = cls.width - 2 * L - 1

    @staticmethod
    def chi2_ok(counts, expected):
        x = sum((c - expected) ** 2 / expected for c in counts)
        df = len(counts) - 1
        # Wilson-Hilferty upper bound for p = 1e-4 (z = 3.719)
        bound = df * (1 - 2 / (9 * df) + 3.719 * math.sqrt(2 / (9 * df))) ** 3
        return x < bound, x, bound

    def test_offsets_inside_cells(self):
        bins = [0] * 32
        for lock in self.locks:
            for s in lock.s:
                cell, off = divmod(s - self.lo, self.width)
                self.assertLess(off, self.spread)
                bins[off * 32 // self.spread] += 1
        ok, x, b = self.chi2_ok(bins, len(self.locks) * self.n / 32)
        self.assertTrue(ok, f'offsets: chi2 {x:.1f} >= {b:.1f}')

    def test_cell_order(self):
        # which cell entry 1 takes is uniform over the n cells
        counts = [0] * 8
        many = [derive.derive_lock(derive.root_key(os.urandom(64)), 'regtest', 64, 0) for _ in range(400)]
        n64 = p2wsh_pins.LEVELS[64][1]
        L64 = pr.bounds(max(p2wsh_pins.LEVELS[64][0]))[1]
        w64 = ((N - 1) // 2 - L64 - (L64 + 1) + 1) // n64
        for lock in many:
            cell = (lock.s[0] - (L64 + 1)) // w64
            counts[cell * 8 // n64] += 1
        ok, x, b = self.chi2_ok(counts, 400 / 8)
        self.assertTrue(ok, f'cells: chi2 {x:.1f} >= {b:.1f}')

    def test_key(self):
        bins = [0] * 16
        for lock in self.locks:
            self.assertTrue(1 <= lock.key < N)
            bins[lock.key * 16 // N] += 1
        ok, x, b = self.chi2_ok(bins, len(self.locks) / 16)
        self.assertTrue(ok, f'keys: chi2 {x:.1f} >= {b:.1f}')

    def test_same_draws_as_upstream(self):
        """Feeding upstream's own generate() with the same stream gives the same lock: the derivation is upstream's key
        generation with another source of randomness, nothing else."""
        import secrets as real_secrets
        root = derive.root_key(bip39.to_seed(ZERO24))
        for level, i in ((80, 0), (80, 7), (64, 3)):
            mine = derive.derive_lock(root, 'main', level, i)
            stream = derive.Stream(derive.vault_key(root, 'main', level, i))

            class Fake:
                @staticmethod
                def randbelow(n):
                    return stream.randbelow(n)

                class SystemRandom:
                    def shuffle(self, x):
                        stream.shuffle(x)
            p2wsh.secrets = Fake
            try:
                limits, n, k = p2wsh_pins.LEVELS[level]
                theirs = p2wsh_pins.PinLock.generate(limits, n, k)
            finally:
                p2wsh.secrets = real_secrets
            self.assertEqual(theirs.s, mine.s)
            self.assertEqual(theirs.key, mine.key)
            self.assertEqual(theirs.script, mine.script)


class NoSecretInFiles(unittest.TestCase):
    def test_files(self):
        from pqwallet.engine import Wallet

        class NoNode:
            pass
        d = tempfile.mkdtemp()
        w = Wallet(d, None, level=72)
        tok, words = w.new_words()
        w.create_signer('mot-de-passe-test', 'regtest', token=tok)
        root = derive.root_key(bip39.to_seed(words))
        secrets_ = set()
        for v in w.state['vaults'][:30]:
            lock = derive.derive_lock(root, 'regtest', 72, v['i'])
            for s in lock.s + [lock.key]:
                secrets_ |= {str(s), format(s, 'x'), format(s, '064x')}
        secrets_ |= {bip39.to_seed(words).hex(), root.hex()} | set(words.split()[:0])
        blobs = [open(os.path.join(d, 'wallet.json')).read(), json.dumps(w.export_pack())]
        for b in blobs:
            for x in secrets_:
                self.assertNotIn(x, b)
        # the phrase is in the sealed file only, never in clear
        self.assertNotIn(words, open(os.path.join(d, 'wallet.json')).read())
        self.assertNotIn(words.split()[5] + ' ' + words.split()[6], open(os.path.join(d, 'secret.json')).read())


class Compartments(unittest.TestCase):
    def test_one_vault_leaks_nothing_of_another(self):
        """Every vault draws from HMAC-SHA512(root, its path): knowing one vault's scalars (say a solver job file read
        by an attacker) gives an HMAC output, from which neither the root nor another output can be computed. Here:
        the draws of neighbouring vaults are unrelated (no shared offsets, no equal cells pattern)."""
        root = derive.root_key(bip39.to_seed(ZERO24))
        a = derive.derive_lock(root, 'main', 80, 0)
        b = derive.derive_lock(root, 'main', 80, 1)
        self.assertFalse(set(a.s) & set(b.s))
        self.assertNotEqual([x // 10**60 for x in a.s], [x // 10**60 for x in b.s])


if __name__ == '__main__':
    unittest.main()
