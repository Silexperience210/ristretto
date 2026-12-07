# Installer Ristretto sur ton Umbrel, puis faire le premier test sur mainnet

Compte environ 30 minutes, plus le temps de compilation de l'image par GitHub (environ 40 minutes la première fois).

## Avant de commencer

- L'app **Bitcoin Node** est installée sur ton Umbrel et **entièrement synchronisée**.
- Ton nœud n'est **pas élagué** (« pruned »). Sinon, une restauration ne pourra pas relire les blocs depuis l'arrivée de
  PQSB.
- Prévois 20 000 à 50 000 sats pour le test, envoyés depuis un autre wallet.

## 1. Mettre le code sur GitHub

1. Crée le dépôt `Silexperience210/ristretto` et pousse tout le dossier.
2. Va dans l'onglet **Actions** du dépôt et attends que le workflow « tests and image » soit vert. Il lance :
   - les tests unitaires ;
   - les tests de bout en bout sur un vrai Bitcoin Core, avec le vérificateur de consensus et une signature au
     niveau 80 ;
   - le test dans le navigateur ;
   - puis la construction de l'image pour amd64 et arm64.
3. Pour publier une version, crée le tag `v1.0.0` (`git tag v1.0.0 && git push --tags`). L'image
   `ghcr.io/silexperience210/ristretto:1.0.0` est alors construite.
4. Dans GitHub, **Profil → Packages → ristretto → Package settings**, règle la visibilité. Umbrel ne sait télécharger
   qu'une image **publique**. Lis d'abord la note sur la licence d'Espresso dans le README.

## 2. Créer ton store Umbrel

1. Crée un second dépôt, par exemple `Silexperience210/umbrel-store`, avec le contenu du dossier `umbrel-store/`. Le
   fichier `umbrel-app-store.yml` doit être à la racine.
2. Dans `silex-ristretto/docker-compose.yml`, fixe l'image sur son empreinte. Tu la trouves dans la page du package
   sur GitHub :
   `ghcr.io/silexperience210/ristretto:1.0.0@sha256:…`
3. Sur ton Umbrel, ouvre **App Store**, puis le menu **⋯** en haut à droite, puis **Community App Stores**. Colle l'URL
   du dépôt et ajoute-le.
4. Ouvre le store « Silexperience » et installe **Ristretto**. Umbrel le relie tout seul à ton nœud Bitcoin.

## 3. Créer ton wallet

1. Ouvre l'app (depuis ton PC ou ton téléphone, sur le même réseau que l'Umbrel).
2. **Créer un wallet**, puis choisis un mot de passe. Il est demandé à chaque envoi.
3. Écris les **24 mots sur papier**, dans l'ordre. Ne les prends pas en photo et ne les tape nulle part ailleurs.
4. Recopie les 3 mots demandés. Le wallet est créé.
5. Dans **Réglages**, appuie sur **Mesurer la vitesse**. Le wallet affiche alors le temps de calcul d'un envoi sur ton
   mini-PC.

## 4. Premier test sur mainnet

**Recevoir**

1. Onglet **Recevoir** : scanne le QR ou copie l'adresse (`bc1q…`, longue, c'est normal).
2. Depuis ton autre wallet, envoie 20 000 à 50 000 sats, **une seule fois**, sur cette adresse.
3. L'écran passe à « Paiement détecté », puis à « Reçu et protégé » après une confirmation.
4. Ouvre **Coffres**, puis le coffre 0. Tu y vois les 79 engagements, encore tous secrets.

**Envoyer**

1. Onglet **Envoyer** : colle une adresse de ton autre wallet, mets 5 000 sats, choisis **Normal**.
2. Vérifie le récapitulatif : montant, frais (environ 1 100 vB), monnaie vers un nouveau coffre.
3. Saisis ton mot de passe, puis **Signer et envoyer**.
4. Suis les étapes : recherche de la signature (environ 1 à 2 min), les 5 vérifications, puis la diffusion. Tu peux
   fermer la page, le calcul continue.
5. Quand la transaction est confirmée :
   - ton autre wallet a reçu 5 000 sats ;
   - le coffre 0 est « dépensé », et ses 9 cases claires montrent les engagements révélés ;
   - la monnaie apparaît dans un nouveau coffre « protégé ».

**Vérifier ta sauvegarde**

1. **Réglages → Afficher mes 24 mots**, puis compare avec ta feuille.

Tu peux ensuite envoyer le reste vers ton autre wallet avec **Tout**, ou le garder.

## Auditer tes autres wallets

1. Accueil, puis « Tes autres wallets sont-ils exposés ? ».
2. Colle la xpub (ou zpub, ypub) de chaque wallet, une par ligne. Dans Sparrow : Réglages du wallet, puis Export,
   puis « Output descriptor », c'est encore mieux.
3. Lance l'audit. En rouge, les bitcoins dont la clé publique est déjà visible. Pour savoir si d'anciennes adresses
   ont déjà dépensé, coche « Analyse complète » : la relecture peut prendre longtemps sur mainnet.
4. Pour les mettre à l'abri : coche-les, choisis les frais, puis « Préparer la transaction de migration ».
5. Télécharge la `.psbt` et ouvre-la dans ton wallet. Vérifie qu'elle a **une seule sortie**, vers ton coffre, et
   signe-la.
6. Recolle la PSBT signée (ou choisis le fichier), puis « Diffuser ».

## Signer hors ligne (coffre-fort à froid)

Pour un montant plus important, la phrase secrète ne doit pas vivre sur une machine connectée.

1. **Le signataire.** Sur un ordinateur que tu coupes du réseau (Wi-Fi désactivé), avec Docker :
   `docker run --rm -p 127.0.0.1:3210:3210 -v ristretto-signer:/data ghcr.io/silexperience210/ristretto:1.2.0 --offline`
   (avec une carte NVIDIA : image `1.2.0-cuda` et `--gpus all`). Ouvre `http://localhost:3210`.
2. Crée la phrase de 24 mots, en choisissant le réseau `mainnet`.
3. **Exporter les adresses** : tu obtiens un fichier `ristretto-adresses-….json`. Mets-le sur une clé USB.
4. **Sur l'Umbrel** : installe Ristretto, puis « Créer un wallet en lecture seule » et choisis ce fichier.
   L'empreinte affichée (8 caractères) doit être la même des deux côtés.
5. **Pour envoyer** : sur l'Umbrel, prépare l'envoi comme d'habitude, puis « Exporter la demande de signature ».
   Sur le signataire : « Signer une demande », vérifie le récapitulatif, saisis ton mot de passe, puis télécharge le
   fichier signé. Sur l'Umbrel : « Demandes », puis « Importer le fichier signé ». Il est vérifié, testé par ton
   nœud, puis diffusé.
6. Chaque fichier signé rapporte 40 nouvelles adresses à l'Umbrel.

Si tu perds un fichier signé, exporte à nouveau la même demande depuis l'Umbrel : le signataire rend exactement la
même transaction. Il refuse toute transaction différente pour un coffre déjà signé.

## Accélérer un envoi bloqué

Coffres, puis le coffre « dépense en cours », puis « Accélérer cet envoi ». Choisis le taux visé pour l'ensemble.
Ristretto dépense la monnaie de l'envoi vers un nouveau coffre avec les frais qu'il faut. Cela suppose que l'envoi ait
une monnaie : un envoi de tout le coffre, lui, ne peut être accéléré que par le destinataire.

## Notifications

Réglages, puis Notifications. Pour ntfy : installe l'app ntfy sur ton téléphone, abonne-toi à un sujet au nom
difficile à deviner (Ristretto en propose un), puis colle l'adresse du sujet. Si l'app ntfy tourne sur ton Umbrel,
utilise son adresse. Pour Telegram : crée un bot avec @BotFather, puis colle son jeton et l'identifiant de ta
conversation. « Envoyer un test » vérifie que tout arrive.

## Le coffre 124 bits (épargne longue)

Accueil, puis la carte **Coffre 124 bits**. Le premier dépôt demande un coffre habituel confirmé.

- **Déposer** : choisis un montant (10 000 sats minimum) ou « tout le plus gros coffre », puis les frais. Le dépôt
  vient d'un seul coffre et pèse environ 11 000 vB : à 2 sat/vB, compte environ 22 000 sats de frais. Garde ce coffre
  pour des montants qui valent ce prix.
- Le dépôt est **remis à MARA Slipstream**, pas à ton nœud : il dépasse les règles de relais. Il attend un bloc de
  MARA Pool, souvent quelques heures. Tant qu'il n'est pas dans un bloc, la carte indique « dépôt remis au mineur ».
- **Retirer** vide un coffre 124 bits en entier, vers une adresse ou (champ vide) vers un coffre habituel de ce
  wallet. Le retrait pèse environ 1 760 octets. La signature demande 2^28,7 essais : moins d'une minute sur un
  mini-PC récent.
- Si Slipstream ne répond pas, la transaction est **gardée** : ouvre le coffre puis **Renvoyer au mineur** (c'est la
  même transaction, rien de plus n'est révélé). **Copier la transaction** te permet aussi de la soumettre toi-même.
- Pour le premier essai sur mainnet, fais un petit dépôt (par exemple 50 000 sats), attends qu'il soit dans un bloc,
  puis retire-le vers ton propre wallet avant d'y mettre davantage.

Les 24 mots sauvegardent aussi ces coffres : une restauration les retrouve.

## Scanner un QR code, installer l'app sur ton téléphone

Dans **Envoyer**, le bouton à côté de l'adresse ouvre le lecteur.

- En **HTTP** (l'adresse habituelle `http://umbrel.local:3921`), le navigateur interdit la caméra en direct : le
  lecteur te propose de **prendre une photo** du QR code. La photo est lue dans la page.
- En **HTTPS**, la caméra scanne en direct, et le menu du navigateur propose **Ajouter à l'écran d'accueil** :
  Ristretto s'ouvre alors comme une app.

### HTTPS avec Tailscale

1. Installe l'app **Tailscale** sur ton Umbrel et sur ton téléphone, connectés au même compte.
2. Dans la console Tailscale (login.tailscale.com), page **DNS** : active **MagicDNS** puis **HTTPS Certificates**.
   Le nom de ton Umbrel (par exemple `umbrel.ton-reseau.ts.net`) est alors publié dans un registre public de
   certificats : choisis un nom qui ne te gêne pas.
3. Sur l'Umbrel (Paramètres, puis Terminal, ou en SSH), trouve le conteneur Tailscale :
   `sudo docker ps --format '{{.Names}}' | grep -i tailscale`
4. Ouvre Ristretto en HTTPS sur ton réseau Tailscale (remplace le nom du conteneur par celui trouvé) :
   `sudo docker exec NOM_DU_CONTENEUR tailscale serve --bg --https=3443 http://127.0.0.1:3921`
5. Sur ton téléphone, avec Tailscale allumé : `https://umbrel.ton-reseau.ts.net:3443`. Si l'Umbrel te demande de
   te connecter, fais-le une fois.

Pour arrêter : `sudo docker exec NOM_DU_CONTENEUR tailscale serve --https=3443 off`. Seuls tes appareils Tailscale
y ont accès ; rien n'est ouvert sur Internet.

## En cas de souci

| Situation | Que faire |
|---|---|
| « Nœud injoignable » | Vérifie que l'app Bitcoin Node tourne et a fini de se synchroniser. |
| « Pas encore d'estimation de frais » | Ton nœud vient de démarrer. Attends quelques minutes. |
| Transaction bloquée, frais trop bas | Elle ne peut pas être accélérée, et le wallet ne re-signera jamais ce coffre. Attends : elle passera quand le mempool se videra. Si elle disparaît du mempool (en général au bout de 2 semaines), ouvre le coffre et **Diffuser à nouveau la même transaction**. |
| Deux paiements sur la même adresse | Le second est affiché comme bloqué. Évite-le : utilise toujours l'adresse affichée à l'instant. |
| Restaurer pendant qu'un envoi n'est pas confirmé | À éviter. Le wallet restauré ne sait pas qu'une signature a déjà été publiée pour ce coffre. Si cette transaction sortait du mempool sans être minée, il pourrait en signer une seconde, ce qui affaiblirait la protection du coffre. Attends que tes envois soient confirmés avant de restaurer. |
| Umbrel perdu ou réinstallé | Réinstalle l'app, puis **Restaurer avec mes mots**. Le nœud relit la blockchain depuis le bloc 978 000 (quelques minutes) et retrouve tous les coffres. |

## Bon à savoir

- Le niveau de sécurité est fixé à la création (80 bits par défaut). Pour restaurer, garde ce niveau.
- Tes 24 mots + le niveau suffisent à tout retrouver. Le mot de passe, lui, ne sert que sur cet Umbrel.
- Le prix en euros vient de mempool.space : une requête toutes les 5 minutes, sans aucune adresse. Pour le couper,
  mets `PQSB_PRICE: "off"` dans le docker-compose.
