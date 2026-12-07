"""Deterministic vaults: every SegWit PQSB lock of the wallet comes from the recovery phrase, so the 24 words back up
every vault, past and future.

The lock's secrets are drawn exactly as the upstream key generation draws them (qsb2.p2wsh.Lock.generate, called by
qsb2.p2wsh_pins.PinLock.generate): the same cells, the same shuffle, the same ranges. Only the source of randomness
changes: the operating system's generator is replaced by an HMAC-SHA512 stream keyed by the seed and the vault's path
(network, level, index). HMAC-SHA512 is a hash construction, so the derivation adds no assumption that a quantum
computer breaks; a 24-word phrase leaves 128 bits against Grover's search.

The upstream lock checks its own setup (qsb2.p2wsh.Lock.check_setup) on every derived lock: low-s openings, distinct
commitments, windows apart, at most 201 operations.

This derivation is frozen: changing a byte of it would make every existing phrase restore other vaults. tests/
holds vectors that pin it.
"""
import hashlib
import hmac

from . import UPSTREAM  # noqa: F401  (puts the upstream library on the path)
from qsb2 import ecc, legacy_four, p2wsh, p2wsh_pins, predicate as pr
from qsb2.script import hash160, is_strict_der
from qsb2.tx import p2wsh_address

N = p2wsh.N
DOMAIN = b'PQSB-wallet/v1'


class Stream:
    """A deterministic stream of bytes: HMAC-SHA512(key, counter) blocks, read in order."""

    def __init__(self, key: bytes):
        self.key, self.counter, self.buf = key, 0, b''

    def read(self, n):
        while len(self.buf) < n:
            self.buf += hmac.new(self.key, self.counter.to_bytes(8, 'big'), hashlib.sha512).digest()
            self.counter += 1
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def randbelow(self, n):
        """Uniform in [0, n): rejection sampling on k = bit length of n - 1 (no bias: a draw over n is thrown away)."""
        if n <= 0:
            raise ValueError('n must be positive')
        if n == 1:
            return 0
        k = (n - 1).bit_length()
        nbytes = (k + 7) // 8
        while True:
            r = int.from_bytes(self.read(nbytes), 'big') >> (nbytes * 8 - k)
            if r < n:
                return r

    def shuffle(self, x):
        """Fisher-Yates, the algorithm of random.shuffle."""
        for i in reversed(range(1, len(x))):
            j = self.randbelow(i + 1)
            x[i], x[j] = x[j], x[i]


def root_key(seed: bytes) -> bytes:
    return hmac.new(DOMAIN + b'/root', seed, hashlib.sha512).digest()


def vault_key(root: bytes, network: str, level: int, index: int) -> bytes:
    path = f'{network}/p2wsh-pins/{level}/{index}'.encode()
    return hmac.new(root, DOMAIN + b'/vault/' + path, hashlib.sha512).digest()


def derive_lock(root: bytes, network: str, level: int, index: int, test=False):
    """The PinLock of vault `index` at `level` on `network`. test=True gives the test limits of upstream (every
    position 59 bytes, almost no security): for regtest unit tests only, never on mainnet."""
    if test and network == 'main':
        raise ValueError('test limits are never used on mainnet')
    limits, n, k = p2wsh_pins.LEVELS[level]
    if test:
        limits = (59,) * len(limits)
    rng = Stream(vault_key(root, network + ('-test' if test else ''), level, index))
    # --- as qsb2.p2wsh.Lock.generate(limits, n)
    L = pr.bounds(max(limits))[1]
    lo, hi = L + 1, (N - 1) // 2 - L
    width = (hi - lo + 1) // n
    spread = width - 2 * L - 1
    if spread < 1 << 200:
        raise ValueError('the cells are too narrow for this number of entries and limit')
    cells = list(range(n))
    rng.shuffle(cells)
    scalars = [lo + c * width + rng.randbelow(spread) for c in cells]
    key = 1 + rng.randbelow(N - 1)
    # --- as qsb2.p2wsh_pins.PinLock.generate: the pinned lock on those secrets (its constructor checks the setup)
    return p2wsh_pins.PinLock(scalars, key, limits, k)


def witness_bytes(lock):
    """The most bytes the spend's witness can take, marker and flag included: the witness part of
    PinLock.spend_vsize, kept apart so that a spend with any outputs can be sized without the secrets."""
    items = [73]
    for i in range(lock.h):
        items += ([len(lock.tags[0])] if i < lock.k else []) + [lock.D[i], 33, len(lock.openings[0]), 33, 1]
    items.append(len(lock.script))
    size = lambda n: 1 if n < 253 else 3
    return 2 + size(len(items)) + sum(size(n) + n for n in items)


def spend_vsize(witness: int, out_scripts) -> int:
    """The most virtual bytes of a spend of one vault paying `out_scripts`."""
    var = lambda n: 1 if n < 253 else 3
    base = 4 + 1 + 41 + var(len(out_scripts)) + sum(8 + var(len(s)) + len(s) for s in out_scripts) + 4
    return -(-(4 * base + witness) // 4)


def public_info(lock, network):
    """What the wallet keeps without the phrase: the address, the script (both public once spent) and the figures
    of the lock."""
    import math
    return {
        'address': p2wsh_address(network, lock.script),
        'script': lock.script.hex(),
        'spk': (b'\x00\x20' + hashlib.sha256(lock.script).digest()).hex(),
        'witness': witness_bytes(lock),
        'figures': {
            'commitments': lock.n, 'positions': lock.h, 'pins': lock.k, 'lengths': list(lock.D),
            'script_bytes': len(lock.script), 'ops': lock.ops(),
            'signer_log2': round(math.log2(lock.owner_tries()), 2),
            'forgery_log2': round(math.log2(lock.forgery_bound()), 2),
        },
    }


# ---------------------------------------------------------------- the high-security vault (legacy lock, 124 bits)
LEGACY_LEVEL = 124


def legacy_key(root: bytes, network: str, level: int, index: int) -> bytes:
    path = f'{network}/legacy-four/{level}/{index}'.encode()
    return hmac.new(root, DOMAIN + b'/vault/' + path, hashlib.sha512).digest()


def derive_legacy_lock(root: bytes, network: str, index: int, level: int = LEGACY_LEVEL, test=False):
    """The legacy lock with four components (qsb2.legacy_four) of high-security vault `index`. Drawn exactly as
    qsb2.legacy_four.Lock.generate draws: the same shuffles, the same redraws, in the same order; only the source
    changes (an HMAC-SHA512 stream of the phrase, as for the SegWit vaults). test=True: every length 59 bytes, about
    2^4 tries and no security, for regtest tests only."""
    if test and network == 'main':
        raise ValueError('test limits are never used on mainnet')
    D, t, K, Ns = legacy_four.LEVELS[level]
    if test:
        D = (59,) * 4
    rng = Stream(legacy_key(root, network + ('-test' if test else ''), level, index))
    # --- as qsb2.legacy_four.Lock.generate(D, t, K, Ns)
    L = pr.bounds(max(D))[1]
    lo, hi = L + 1, (N - 1) // 2 - L
    seen, vectors = set(), []
    for n in Ns:
        width = (hi - lo + 1) // n
        if width - 2 * L - 1 < 1 << 200:
            raise ValueError('the cells are too narrow')
        cells = list(range(n))
        rng.shuffle(cells)
        v = []
        for c in cells:
            while True:
                s = lo + c * width + rng.randbelow(width - 2 * L - 1)
                h = hashlib.sha1(ecc.der(pr.r, s)).digest()
                if not is_strict_der(h) and h not in seen:
                    break
            seen.add(h)
            v.append(s)
        vectors.append(v)
    xs = []
    while len(xs) < K:
        x = rng.read(32)
        c = hash160(hashlib.sha256(x).digest())
        if not is_strict_der(c) and c not in seen:
            xs.append(x)
            seen.add(c)
    key = 1 + rng.randbelow(N - 1)
    return legacy_four.Lock(D, t, vectors, xs, key)


def legacy_spend_bytes(lock, out_script: bytes) -> int:
    """The most bytes (= virtual bytes: no witness) of the spend of a high-security vault paying `out_script`."""
    return lock.spend_size(out_script)


def legacy_public_info(lock, level=LEGACY_LEVEL):
    """What the wallet keeps without the phrase. The script is the output itself (a bare scriptPubKey of about
    10 kB); no address exists for it."""
    import math
    f = lock.figures()
    base = lock.spend_size(b'\x00\x20' + bytes(32))
    return {
        'script': lock.script.hex(),
        'script_sha256': hashlib.sha256(lock.script).hexdigest(),
        'spend_base': base,                 # bytes of the spend to a 34-byte output script; others: + (len - 34)
        'figures': {
            'lengths': list(lock.D), 'components': 4, 'list': lock.K, 'opens': list(lock.t),
            'scalars': list(lock.Ns), 'script_bytes': len(lock.script), 'ops': lock.ops(),
            'signer_log2': round(f['log2_tries'], 2), 'forgery_log2': round(f['forgery'], 2),
            'level': level,
        },
    }
