# Ristretto

Un wallet Bitcoin résistant au quantique, qui tourne sur ton Umbrel et passe par ton propre nœud.

Le nom : un ristretto, c'est un espresso serré, clin d'œil à Espresso Systems, à qui l'on doit PQSB. Ristretto est un
projet indépendant, sans lien avec Espresso Systems, ni avec « Ristretto255 », une construction sur courbe elliptique qui
porte le même nom.

Il repose sur **PQSB** (Practical Quantum Safe Bitcoin), publié par Espresso Systems le 4 décembre 2026 : tes bitcoins
dorment dans des « coffres » SegWit verrouillés par des signatures à base de hachage. Ça marche sur Bitcoin tel qu'il est
aujourd'hui, sans soft fork.

> ⚠️ **Expérimental.** PQSB n'est pas audité, ce wallet non plus. N'y mets que de petits montants.

![Accueil, réception, coffres](docs/gallery/1.png)

## Ce que fait le wallet

- **Phrase de 24 mots** : elle sauvegarde tous les coffres, passés et futurs. 24 mots (256 bits) plutôt que 12 :
  l'algorithme quantique de Grover divise par deux la sécurité d'une recherche, il reste donc 128 bits.
- **Recevoir** : une adresse neuve par paiement, avec QR code. Le paiement est détecté en direct, puis confirmé.
- **Envoyer** : vers n'importe quelle adresse Bitcoin. La monnaie repart dans un nouveau coffre protégé. Si le montant
  dépasse le plus gros coffre, l'envoi se fait en plusieurs transactions, automatiquement.
- **Solde en euros, historique, détail de chaque coffre.**
- **Preuves de chaque signature** : la grille des 79 engagements de hachage du coffre, les 9 ouvertures révélées, la
  borne de falsification (≤ 2⁻⁸⁰ par essai au niveau 80), le nombre d'essais réels, et cinq vérifications faites
  avant toute diffusion :
  1. le script rejoué par le modèle d'Espresso ;
  2. les règles de relais P2WSH standard ;
  3. la bibliothèque de consensus de Bitcoin Core ;
  4. la même signature placée sur une transaction modifiée d'un satoshi, qui doit être refusée ;
  5. `testmempoolaccept` par ton nœud.
- **Restauration** : ton nœud relit la blockchain depuis l'arrivée de PQSB (bloc 978 000) et retrouve tes coffres, y
  compris ceux déjà dépensés.

## Nouveautés de la version 1.2

- **Coffre 124 bits.** Pour l'épargne longue : le verrou « Legacy » de PQSB, à quatre composantes, borne la chance
  d'un faussaire à 2⁻¹²⁴ par essai (contre 2⁻⁸⁰ pour les coffres habituels). Il se calcule depuis la même phrase de
  24 mots (même méthode que les coffres habituels, prouvée identique à la génération de clés d'Espresso). Son
  script (≈ 10 000 octets) dépasse les règles de relais : dépôt et retrait vont directement chez un mineur, MARA
  Slipstream, comme la transaction de démonstration d'Espresso. Signature : 2^28,7 essais, environ 40 secondes sur
  2 cœurs avec le solveur natif. Mêmes garde-fous : modèle d'Espresso, consensus Bitcoin Core (obligatoire sur
  mainnet), test d'une transaction modifiée d'un satoshi, jamais deux signatures.
- **Scanner un QR code** pour envoyer : en direct avec la caméra (en HTTPS), ou en prenant une photo (marche partout,
  même en simple HTTP sur le réseau local). Les liens `bitcoin:…?amount=` remplissent aussi le montant.
- **Application installable** (PWA) : « Ajouter à l'écran d'accueil » depuis le téléphone, en HTTPS. La page s'ouvre
  même quand l'Umbrel répond lentement ; les données du wallet, elles, ne sont jamais mises en cache.
- **HTTPS par Tailscale** : la marche à suivre est dans le guide.
- **Suivi automatique de PQSB** : chaque jour, la CI regarde si Espresso a publié du nouveau code, relance tous les
  tests dessus et ouvre une issue avec le résultat.

## Nouveautés de la version 1.1

- **Audit d'exposition quantique.** Tu colles les xpub, descripteurs ou adresses de tes autres wallets. Ton nœud
  repère les bitcoins dont la clé publique est déjà sur la blockchain : sorties P2PK, Taproot, adresses qui ont déjà
  servi à dépenser. Tout reste local. Ristretto prépare ensuite une PSBT de migration vers un coffre : ton autre
  wallet (Sparrow, Electrum, un portefeuille matériel) la signe, puis Ristretto vérifie qu'elle paie exactement le
  coffre avant de la diffuser.
  - L'analyse rapide (`scantxoutset`) prend quelques minutes et marche même sur un nœud élagué.
  - L'analyse complète relit l'historique depuis l'année choisie.
- **Signature hors ligne.** La phrase secrète vit sur un ordinateur jamais connecté (`--offline`). L'Umbrel, en
  lecture seule, ne garde que les adresses. Les fichiers passent par clé USB. Le signataire ne croit rien de ce que
  l'Umbrel lui envoie : il relit la transaction de financement, recalcule la monnaie depuis la phrase et vérifie que
  l'adresse affichée est bien celle payée. L'Umbrel, de son côté, refait toutes les vérifications avant de
  diffuser.
- **Accélération (CPFP).** Un envoi bloqué se débloque en dépensant sa propre monnaie vers un nouveau coffre, avec
  assez de frais pour que les deux transactions passent ensemble. Ça marche aussi avec le signataire hors ligne.
- **Solveur GPU.** L'image `-cuda` utilise une carte NVIDIA (pratique pour le signataire sur un PC). Si le GPU
  échoue, le calcul continue sur le processeur, automatiquement.
- **Notifications** via ntfy (l'app ntfy sur ton Umbrel, ou ntfy.sh) et Telegram : paiement reçu, paiement
  confirmé, signature terminée, envoi confirmé, envoi bloqué, audit terminé. Les montants peuvent être masqués.

## Les règles de sécurité appliquées

| Règle | Pourquoi |
|---|---|
| Un coffre ne signe qu'une seule fois, jamais deux. | Une deuxième signature révélerait d'autres secrets du coffre. |
| La dépense est écrite sur le disque avant d'être montrée au nœud. | Après un plantage, le wallet sait toujours ce qui a été signé. |
| Seuls les paiements confirmés sont dépensés. | Un paiement non confirmé peut être remplacé, et la signature serait perdue pour rien. |
| Une adresse payée deux fois : le second paiement est affiché comme bloqué. | Le dépenser exigerait une seconde signature. |
| Pas d'estimation de frais sur mainnet : le wallet refuse d'envoyer. | Une transaction PQSB ne peut pas être accélérée après coup. |
| Sur mainnet, le vérificateur de consensus de Bitcoin Core est obligatoire. | Comme dans les outils d'Espresso. |
| Ton nœud ne connaît que tes adresses, jamais tes secrets. | Il sert de portefeuille « en lecture seule ». |
| La phrase est chiffrée (scrypt + AES-256-GCM) par ton mot de passe. | Elle n'est déchiffrée que le temps d'une signature. |

## Combien de temps prend un envoi ?

La signature est un calcul d'environ 2³² essais au niveau 80 :

- environ 1 min 30 sur un mini-PC x86 récent (4 cœurs avec instructions SHA) ;
- environ 3 min 30 sur 2 cœurs, mesuré pendant les tests ;
- plus de 10 min sur un Raspberry Pi.

C'est un tirage au sort : un envoi peut finir bien plus tôt (26 s pendant un test) ou prendre 3 fois plus longtemps.
L'écran affiche la « chance cumulée d'avoir trouvé ».

**Frais** : un envoi pèse environ 1 100 vB, soit à peu près 2 200 sats à 2 sat/vB. Reçois donc au moins 20 000 sats
par coffre.

## Installer sur Umbrel

Voir [docs/GUIDE.md](docs/GUIDE.md), qui contient aussi le premier test sur mainnet pas à pas.

## Développer et tester

```sh
scripts/fetch_upstream.sh            # le code PQSB d'Espresso, à la version figée (upstream/COMMIT)
scripts/build_native.sh              # le solveur (C++) et le vérificateur de consensus (Rust)
python3 -m unittest tests/test_unit.py
BITCOIN_BIN=/chemin/vers/bitcoin/bin python3 -m unittest -v tests/test_e2e.py     # regtest, vrai Bitcoin Core
PQSB_TEST_L80=1 ...                  # en plus : une vraie signature au niveau 80
tests/ui_test.sh                     # le parcours 1.0 dans Chromium (Playwright)
python3 tests/ui_more.py             # le parcours 1.1 : signature hors ligne, audit, accélération, notifications
python3 tests/ui_safe.py             # le parcours 1.2 : app installable, lecteur QR, coffre 124 bits
python3 -m unittest tests/test_adversarial.py tests/test_audit.py tests/test_offline.py tests/test_cpfp.py \
    tests/test_gpu_fallback.py tests/test_notify.py tests/test_derivation_review.py tests/test_highsec.py
PQSB_TEST_L124=1 python3 -m unittest tests/test_highsec.py    # en plus : dépôt et retrait aux vraies longueurs
```

La CI GitHub (`.github/workflows/ci.yml`) lance tout cela, avec le vérificateur de consensus obligatoire. Elle publie
ensuite l'image `ghcr.io/silexperience210/ristretto` pour amd64 et arm64.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `app/pqwallet/bip39.py` | Phrase de 24 mots (identique à la référence Trezor) |
| `app/pqwallet/derive.py` | Coffres déterministes : la génération de clés d'Espresso, alimentée par HMAC-SHA512 depuis la phrase (dérivation figée par des vecteurs de test) |
| `app/pqwallet/engine.py` | Le wallet : synchronisation, plans d'envoi, signature, vérifications, restauration |
| `app/pqwallet/offline.py` | Signataire hors ligne et wallet en lecture seule : paquets, demandes, fichiers signés |
| `app/pqwallet/highsec.py` | Coffre 124 bits : dépôt, retrait, vérifications, suivi |
| `app/pqwallet/slipstream.py` | Remise directe des transactions non standard au mineur (MARA Slipstream) |
| `app/pqwallet/audit.py` | Audit d'exposition quantique et PSBT de migration |
| `app/pqwallet/notify.py` | Notifications ntfy et Telegram |
| `app/pqwallet/node.py` | Bitcoin Core en RPC, portefeuille de surveillance sans clé |
| `app/pqwallet/server.py` | API JSON et page web |
| `app/web/` | L'interface (JavaScript simple, polices et QR embarqués, rien chargé de l'extérieur) |
| `upstream/` | Le code PQSB d'Espresso (`qsb2`, solveur, vérificateur), récupéré à un commit figé, jamais modifié |
| `umbrel-store/` | Le store communautaire Umbrel (à publier comme dépôt séparé) |

## Licence du code d'Espresso

Le dépôt `EspressoSystems/PQSB` ne publie pas de licence pour l'instant. Ce dépôt ne contient pas leur code : il est
récupéré au moment de la compilation. En revanche, l'image Docker, elle, le contient. Avant de la rendre publique ou de
proposer l'app à d'autres, demande l'autorisation à Espresso ou attends qu'ils publient une licence.
