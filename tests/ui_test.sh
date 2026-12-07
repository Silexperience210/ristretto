#!/bin/sh
# The page in a real browser against a throwaway regtest node: create, receive, send, proofs, settings.
# Needs BITCOIN_BIN, the native tools built, and Playwright with Chromium.
set -e
cd "$(dirname "$0")/.."
INFO=/tmp/pqsb-ui-node.json
DATA=$(mktemp -d)
rm -f "$INFO"
python3 tests/dev_node.py --info "$INFO" > /tmp/pqsb-ui-node.log 2>&1 &
NODE=$!
trap 'kill $SERVER $NODE 2>/dev/null; wait 2>/dev/null; rm -rf "$DATA"' EXIT
for i in $(seq 60); do [ -s "$INFO" ] && break; sleep 0.5; done
eval "$(python3 -c "import json;d=json.load(open('$INFO'));print(' '.join(f'export {k}={v}' for k,v in d.items() if k.startswith('BITCOIN')))")"
(cd app && PQSB_PRICE=off PQSB_DATA="$DATA" PQSB_LEVEL=${PQSB_UI_LEVEL:-72} exec python3 -m pqwallet.server --host 127.0.0.1 --port 3299) > /tmp/pqsb-ui-server.log 2>&1 &
SERVER=$!
for i in $(seq 40); do curl -sf http://127.0.0.1:3299/api/status > /dev/null && break; sleep 0.5; done
python3 tests/ui_walkthrough.py --url http://127.0.0.1:3299/ --info "$INFO" --shots "${PQSB_SHOTS:-/tmp/pqsb-shots}" | tee /tmp/pqsb-ui-result.json
python3 -c "import json,sys; r=json.load(open('/tmp/pqsb-ui-result.json')); sys.exit(0 if r['ok'] else 1)"
