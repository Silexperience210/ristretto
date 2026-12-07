"""A throwaway regtest node (Bitcoin Core) with a wallet of play coins, for the end-to-end tests."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'app'))

from pqwallet.node import Node, RPCError, sats  # noqa: E402

BITCOIN_BIN = os.environ.get('BITCOIN_BIN', '/home/claude/dl/btc/bitcoin-32.1/bin')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Regtest:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix='pqsb-regtest-')
        self.port, self.p2p = free_port(), free_port()
        self.user, self.password = 'pqsb', 'pqsbtest'
        args = [os.path.join(BITCOIN_BIN, 'bitcoind'), '-regtest', f'-datadir={self.dir}', f'-rpcport={self.port}',
                f'-port={self.p2p}', f'-rpcuser={self.user}', f'-rpcpassword={self.password}', '-fallbackfee=0.0002',
                '-listen=0', '-server=1', '-txindex=0', '-printtoconsole=0', '-rpcworkqueue=64', '-rpcthreads=8']
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.node = Node(f'http://127.0.0.1:{self.port}', self.user, self.password)
        for _ in range(200):
            try:
                self.node.call('getblockchaininfo')
                break
            except Exception:
                time.sleep(0.1)
        self.node.call('createwallet', 'payer')
        self.addr = self.node.call('getnewaddress', '', 'bech32', wallet='payer')
        self.mine(110)

    def call(self, *a, **k):
        return self.node.call(*a, **k)

    def payer(self, method, *a):
        return self.node.call(method, *a, wallet='payer')

    def mine(self, n=1):
        return self.node.call('generatetoaddress', n, self.addr)

    def pay(self, address, sats_):
        return self.payer('sendtoaddress', address, f'{sats_ / 1e8:.8f}')

    def stop(self):
        try:
            self.node.call('stop')
            self.proc.wait(30)
        except Exception:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)
