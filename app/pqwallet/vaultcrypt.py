"""The recovery phrase at rest: scrypt (memory-hard, from the password) and AES-256-GCM. AES-256 keeps 128 bits
against Grover's search."""
import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SCRYPT = dict(n=1 << 15, r=8, p=1)          # 32 MiB, about 0.1 s on a mini-PC
MIN_PASSWORD = 8


class BadPassword(ValueError):
    pass


def _kdf(password: str, salt: bytes, n, r, p) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=128 * 1024 * 1024, dklen=32)


def seal(secret: dict, password: str) -> dict:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f'mot de passe trop court : {MIN_PASSWORD} caractères minimum')
    salt, nonce = os.urandom(16), os.urandom(12)
    key = _kdf(password, salt, **SCRYPT)
    ct = AESGCM(key).encrypt(nonce, json.dumps(secret).encode(), b'pqsb-wallet/v1')
    b = lambda x: base64.b64encode(x).decode()
    return {'v': 1, 'kdf': 'scrypt', **SCRYPT, 'salt': b(salt), 'nonce': b(nonce), 'ct': b(ct)}


def open_sealed(box: dict, password: str) -> dict:
    d = lambda k: base64.b64decode(box[k])
    key = _kdf(password, d('salt'), box['n'], box['r'], box['p'])
    try:
        pt = AESGCM(key).decrypt(d('nonce'), d('ct'), b'pqsb-wallet/v1')
    except Exception:
        raise BadPassword('mot de passe incorrect') from None
    return json.loads(pt)
