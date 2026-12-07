"""BIP39 recovery phrases (English wordlist). 24 words = 256 bits of entropy: Grover's algorithm halves the bits a
quantum search must cover, so 24 words keep 128 bits against a quantum computer, where 12 words would keep 64."""
import hashlib
import os
import secrets
import unicodedata

_HERE = os.path.dirname(os.path.abspath(__file__))
WORDLIST_SHA256 = '2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda'


def _load():
    with open(os.path.join(_HERE, 'data', 'english.txt'), 'rb') as f:
        raw = f.read()
    if hashlib.sha256(raw).hexdigest() != WORDLIST_SHA256:
        raise RuntimeError('the BIP39 wordlist is not the official one')
    words = raw.decode().split()
    assert len(words) == 2048
    return words


WORDS = _load()
INDEX = {w: i for i, w in enumerate(WORDS)}


class InvalidMnemonic(ValueError):
    pass


def from_entropy(entropy: bytes) -> str:
    if len(entropy) not in (16, 20, 24, 28, 32):
        raise ValueError('entropy of 128 to 256 bits')
    bits = len(entropy) * 8
    cs = bits // 32
    n = int.from_bytes(entropy, 'big') << cs | (hashlib.sha256(entropy).digest()[0] >> (8 - cs))
    total = bits + cs
    return ' '.join(WORDS[(n >> (total - 11 * (i + 1))) & 0x7ff] for i in range(total // 11))


def generate(words: int = 24) -> str:
    return from_entropy(secrets.token_bytes(words * 4 // 3))


def normalize(phrase: str) -> list:
    return unicodedata.normalize('NFKD', phrase).lower().split()


def to_entropy(phrase: str) -> bytes:
    """The entropy of a phrase, or InvalidMnemonic naming what is wrong."""
    words = normalize(phrase)
    if len(words) not in (12, 15, 18, 21, 24):
        raise InvalidMnemonic(f'{len(words)} mots : il en faut 24 (ou 12, 15, 18, 21)')
    bad = [w for w in words if w not in INDEX]
    if bad:
        raise InvalidMnemonic('mot inconnu : ' + ', '.join(bad[:3]))
    n = 0
    for w in words:
        n = n << 11 | INDEX[w]
    total = len(words) * 11
    cs = total // 33
    bits = total - cs
    entropy = (n >> cs).to_bytes(bits // 8, 'big')
    if (n & ((1 << cs) - 1)) != hashlib.sha256(entropy).digest()[0] >> (8 - cs):
        raise InvalidMnemonic('la somme de contrôle ne correspond pas : un mot est faux ou dans le mauvais ordre')
    return entropy


def is_valid(phrase: str) -> bool:
    try:
        to_entropy(phrase)
        return True
    except InvalidMnemonic:
        return False


def to_seed(phrase: str, passphrase: str = '') -> bytes:
    to_entropy(phrase)
    m = ' '.join(normalize(phrase)).encode()
    salt = unicodedata.normalize('NFKD', 'mnemonic' + passphrase).encode()
    return hashlib.pbkdf2_hmac('sha512', m, salt, 2048)
