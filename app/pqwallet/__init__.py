"""Ristretto: a quantum-safe Bitcoin wallet built on Espresso Systems' Practical Quantum Safe Bitcoin (SegWit PQSB).

The upstream library `qsb2` (EspressoSystems/PQSB, pinned commit in upstream/COMMIT) does the cryptography: the lock
scripts, the signer's search, the script model and the checks. This package adds what a wallet needs around it: a
recovery phrase, deterministic vaults, encrypted storage, a Bitcoin Core backend, change to a fresh vault, history,
proofs and an interface.
"""
import os
import sys

VERSION = '1.2.0'

UPSTREAM = os.environ.get('PQSB_UPSTREAM') or os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', '..', 'upstream'))
if UPSTREAM not in sys.path:
    sys.path.insert(0, UPSTREAM)
