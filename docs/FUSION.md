# Pourquoi Ristretto ne fusionne pas les coffres

Fusionner, ce serait dépenser plusieurs coffres dans une seule transaction pour en faire un seul. Ça économiserait des
frais quand les réceptions se sont accumulées en petits coffres. Avec PQSB tel qu'Espresso l'a publié (commit
d021ad9), c'est hors de portée.

## Le calcul

La signature PQSB d'une entrée est trouvée en faisant varier le `locktime` de la transaction et la `sequence` de
l'entrée, jusqu'à ce que l'empreinte BIP143 de cette entrée tombe juste : environ 2³² essais au niveau 80.

Cette empreinte est en mode SIGHASH_ALL (`qsb2/tx.py`, `bip143_preimage`). Elle couvre :

- les points de sortie de **toutes** les entrées ;
- les `sequence` de **toutes** les entrées ;
- le `locktime` ;
- **toutes** les sorties.

Avec deux coffres A et B dans la même transaction, chercher la solution de B change la `sequence` de B ou le
`locktime`, donc l'empreinte de A, et la solution déjà trouvée pour A ne vaut plus rien. L'inverse est vrai aussi.
Il faut donc un essai qui réussisse pour A et pour B en même temps : environ 2³² × 2³² = 2⁶⁴ essais. À 40 millions
d'essais par seconde, cela fait plus de 14 000 ans.

## Ce qui le permettrait

Une version de PQSB où l'empreinte d'une entrée ne dépend pas des autres, par exemple avec SIGHASH_ANYONECANPAY, ou
avec un nonce propre à chaque entrée. Ce changement touche le script de verrouillage : c'est à Espresso de le
concevoir et de l'analyser. La veille automatique des mises à jour de PQSB (`.github/workflows/upstream.yml`)
signalera toute nouvelle version.

## En attendant

- Reçois des montants raisonnables (au moins 20 000 sats) plutôt que beaucoup de petits paiements.
- Un envoi plus gros que ton plus gros coffre se fait déjà en plusieurs transactions, automatiquement.
- Un coffre trop petit pour payer sa propre dépense est signalé à part dans le solde.
