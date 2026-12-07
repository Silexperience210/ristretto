"""A regtest node for trying the app by hand: prints the environment for the server, then mines a block every
`--every` seconds (0: never) until stopped. Commands in a file `cmd` in its folder: `pay ADDRESS SATS`, `mine N`."""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--every', type=float, default=0)
ap.add_argument('--info', default='/tmp/pqsb-dev-node.json')
a = ap.parse_args()
rt = Regtest()
info = {'BITCOIN_RPC_HOST': '127.0.0.1', 'BITCOIN_RPC_PORT': str(rt.port), 'BITCOIN_RPC_USER': rt.user,
        'BITCOIN_RPC_PASS': rt.password, 'payer_address': rt.addr, 'dir': rt.dir}
json.dump(info, open(a.info, 'w'))
print(json.dumps(info), flush=True)
cmd = a.info + '.cmd'
last = time.time()
try:
    while True:
        if os.path.exists(cmd):
            for line in open(cmd).read().splitlines():
                p = line.split()
                try:
                    if p[0] == 'pay':
                        print('paid', rt.pay(p[1], int(p[2])), flush=True)
                    elif p[0] == 'mine':
                        rt.mine(int(p[1]))
                        print('mined', p[1], flush=True)
                except Exception as e:
                    print('error', line, e, flush=True)
            os.unlink(cmd)
        if a.every and time.time() - last > a.every:
            rt.mine(1)
            last = time.time()
        time.sleep(0.3)
finally:
    rt.stop()
