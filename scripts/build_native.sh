#!/bin/sh
# Compile les deux outils natifs d'Espresso (PQSB) à partir des sources figées dans upstream/ :
#   - le solveur de signature (C++, instructions SHA d'Intel/AMD quand le CPU les a)
#   - le vérificateur de consensus (Rust, bibliothèque officielle de Bitcoin Core)
# Usage : scripts/build_native.sh [dossier upstream]
set -e
UP="${1:-$(dirname "$0")/../upstream}"
UP="$(cd "$UP" && pwd)"
S="$UP/solver"

g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -pthread -o "$S/search_cpu" "$S/search.cu"
echo "built search_cpu"
case "$(uname -m)" in
  x86_64|amd64)
    if [ "${PQSB_FORCE_SHANI:-0}" = 1 ] || grep -qw sha_ni /proc/cpuinfo 2>/dev/null; then
      g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -DQSB_X86_SHA -msha -msse4.1 -pthread -o "$S/search_shani_cpu" "$S/search.cu"
      echo "built search_shani_cpu"
    fi ;;
  arm64|aarch64)
    g++ -O2 -std=gnu++17 -x c++ -DQSB_HOST_BUILD -DQSB_ARM_SHA -pthread -o "$S/search_armsha_cpu" "$S/search.cu"
    echo "built search_armsha_cpu" ;;
esac

cargo build --release --locked --manifest-path "$UP/verifier/Cargo.toml" --target-dir "$UP/verifier/target"
echo "built qsb_verify"
