#!/bin/sh
# Récupère le code PQSB d'Espresso Systems au commit figé dans upstream/COMMIT (qsb2, sources du solveur et du
# vérificateur). Rien n'est modifié dans ce code.
set -e
cd "$(dirname "$0")/.."
COMMIT="$(cat upstream/COMMIT 2>/dev/null || echo d021ad902931f606430276268941856df11f1415)"
TMP="$(mktemp -d)"
git clone -q https://github.com/EspressoSystems/PQSB.git "$TMP/pqsb"
git -C "$TMP/pqsb" checkout -q --detach "$COMMIT"
test "$(git -C "$TMP/pqsb" rev-parse HEAD)" = "$COMMIT"
U="$TMP/pqsb/pqai-btc-everything/implementation-app"
rm -rf upstream/qsb2 upstream/solver upstream/verifier
mkdir -p upstream/solver upstream/verifier
cp -r "$U/qsb2" upstream/qsb2
cp "$U"/solver/*.cu "$U"/solver/*.h upstream/solver/
cp -r "$U/verifier/Cargo.toml" "$U/verifier/Cargo.lock" "$U/verifier/src" upstream/verifier/
echo "$COMMIT" > upstream/COMMIT
rm -rf "$TMP"
echo "upstream PQSB at $COMMIT"
