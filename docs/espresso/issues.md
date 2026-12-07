# Two issues for EspressoSystems/PQSB

Post them from your GitHub account at https://github.com/EspressoSystems/PQSB/issues/new (one issue each). They are
written in English, the language of the repository. Replace the repository link if you renamed it.

---

## Issue 1

**Title:** License for the PQSB implementation?

**Body:**

Hi, and thanks for publishing PQSB with its implementation.

The repository has no LICENSE file, so by default nobody may redistribute the code. I am building Ristretto, an
open-source quantum-safe Bitcoin wallet for Umbrel nodes on top of `qsb2` (pinned at d021ad9, unchanged):
https://github.com/Silexperience210/ristretto

My repository does not contain your code: CI fetches it at the pinned commit. But the Docker image that Umbrel
installs does contain `qsb2`, the solver and the verifier. Could you add a license (MIT or Apache-2.0 would make this
straightforward), or tell me under which terms a wallet may ship your code?

Thank you!

---

## Issue 2

**Title:** Review request: deterministic SegWit PQSB vaults from a BIP39 phrase

**Body:**

Ristretto (https://github.com/Silexperience210/ristretto) uses `qsb2` unchanged, with one addition: each `PinLock`'s
secrets are drawn from a 24-word BIP39 phrase instead of the OS, through an HMAC-SHA512 stream that replaces
`secrets.randbelow` and `SystemRandom().shuffle` in `Lock.generate`. One phrase then backs up every vault.

A test feeds this stream to your own `PinLock.generate` and gets the very same lock, so the derivation is your key
generation with another source of randomness. The construction, the claims and the tests are in one page:
https://github.com/Silexperience210/ristretto/blob/main/docs/espresso/DERIVATION.md

Would you be willing to look at it, in particular:
1. Does anything in your security argument rely on the secrets coming from the OS rather than a seeded,
   cryptographically strong stream?
2. Is there a property of the scalars (beyond what `check_setup` enforces) that a derivation must keep?
3. Any objection to wallets restoring vaults from a phrase, given the one-signature-per-vault rule?

Happy to adapt the derivation to whatever you recommend, or to contribute it upstream if useful.
