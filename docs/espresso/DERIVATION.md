# Deterministic SegWit PQSB vaults from a BIP39 phrase

Ristretto is a wallet built on `qsb2` (EspressoSystems/PQSB at commit d021ad9). It uses upstream's code unchanged,
with one addition: the secrets of each `PinLock` come from a 24-word BIP39 phrase instead of the operating system,
so that one backup restores every vault. This note describes that addition so it can be reviewed.

Code: `app/pqwallet/derive.py` (about 60 lines). Tests: `tests/test_unit.py`, `tests/test_derivation_review.py`.

## Construction

```
seed     = BIP39 seed of a 24-word phrase (PBKDF2-HMAC-SHA512, 2048 rounds; 256 bits of entropy)
root     = HMAC-SHA512(key = "PQSB-wallet/v1/root", msg = seed)
vkey(i)  = HMAC-SHA512(key = root, msg = "PQSB-wallet/v1/vault/" || network || "/p2wsh-pins/" || level || "/" || i)
stream   = HMAC-SHA512(vkey, uint64_be(0)) || HMAC-SHA512(vkey, uint64_be(1)) || ...
```

`randbelow(n)`: read ceil(k/8) bytes with k = bitlen(n - 1), keep the top k bits, reject if >= n, repeat.
`shuffle(x)`: Fisher-Yates as `random.shuffle` (for i from len-1 down to 1: j = randbelow(i + 1), swap).

These two replace `secrets.randbelow` and `secrets.SystemRandom().shuffle` in `qsb2.p2wsh.Lock.generate`; the
derived lock is then built by `qsb2.p2wsh_pins.PinLock(scalars, key, limits, k)`, whose constructor runs
`check_setup` (low-s openings, distinct commitments, windows apart, at most 201 operations).

`tests/test_derivation_review.py::test_same_draws_as_upstream` patches `qsb2.p2wsh.secrets` with this stream and calls
upstream's own `PinLock.generate`: it returns exactly the derived lock. The derivation is upstream's key generation
with another source of randomness, nothing else.

## Claims we would like checked

1. **Entropy.** 256 bits of phrase entropy; every step is a hash or HMAC, so a quantum search over the phrase costs
   about 2^128 (Grover). Each scalar is drawn from more than 2^200 values, as upstream requires.
2. **Uniformity.** The draws match upstream's distribution (rejection sampling, Fisher-Yates); chi-square tests on
   offsets within cells, cell order and the ordinary key pass at a 1e-4 false alarm rate.
3. **Compartments.** A vault's secrets are an HMAC output under its own key: learning them (for instance from a
   solver job file) reveals neither the root nor another vault's secrets.
4. **No secret in files.** wallet.json, the address pack, signing requests and signed files hold addresses, scripts
   and sizes only: no scalar, key, seed or word (tested).
5. **One signature per vault.** A spend is written down before it leaves the machine; a vault whose spend may have
   left never signs a second, different transaction. A restored wallet learns which vaults are spent from the chain.

## Known limits

* A restore cannot know a spend that was signed and broadcast but never mined (dropped from mempools): it could sign
  that vault again. The guide tells users not to restore while a send is unconfirmed.
* The derivation path fixes the level; a wallet restores the vaults of one level.
