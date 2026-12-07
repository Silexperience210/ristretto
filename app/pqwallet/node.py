"""Bitcoin Core over JSON-RPC: the wallet's own node (on Umbrel, the Bitcoin Node app). The wallet keeps a watch-only
descriptor wallet in the node, holding the addresses of its vaults and no key, so that the node finds payments,
confirmations and spends; private material never reaches the node."""
import base64
import json
import os
import urllib.error
import urllib.request
from decimal import Decimal

WATCH_WALLET = os.environ.get('PQSB_WATCH_WALLET', 'ristretto-watch')


class RPCError(Exception):
    def __init__(self, method, code, message):
        super().__init__(f'{method}: {message} ({code})')
        self.method, self.code, self.message = method, code, message


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPEN = urllib.request.build_opener(_NoRedirect).open


def sats(btc) -> int:
    return int((Decimal(str(btc)) * 100_000_000).to_integral_value())


class Node:
    def __init__(self, url, user=None, password=None, cookie=None, timeout=120):
        self.url, self.user, self.password, self.cookie, self.timeout = url.rstrip('/'), user, password, cookie, timeout

    @classmethod
    def from_env(cls, env=os.environ):
        host = env.get('BITCOIN_RPC_HOST', '127.0.0.1')
        port = env.get('BITCOIN_RPC_PORT', '8332')
        return cls(f'http://{host}:{port}', env.get('BITCOIN_RPC_USER'), env.get('BITCOIN_RPC_PASS'),
                   env.get('BITCOIN_RPC_COOKIE'))

    def _auth(self):
        if self.user:
            raw = f'{self.user}:{self.password or ""}'.encode()
        elif self.cookie:
            with open(self.cookie, 'rb') as f:
                raw = f.read().strip()
        else:
            raise ConnectionError('no RPC credentials: set BITCOIN_RPC_USER and BITCOIN_RPC_PASS, or BITCOIN_RPC_COOKIE')
        return 'Basic ' + base64.b64encode(raw).decode()

    def call(self, method, *params, wallet=None, timeout=None):
        url = self.url + (f'/wallet/{wallet}' if wallet else '/')
        body = json.dumps({'jsonrpc': '1.0', 'id': 'pqsb', 'method': method, 'params': list(params)}).encode()
        req = urllib.request.Request(url, body, {'Content-Type': 'application/json', 'Authorization': self._auth()})
        try:
            with _OPEN(req, timeout=timeout or self.timeout) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise ConnectionError('the node refused the RPC credentials') from None
            data = e.read()
            if not data:
                raise RPCError(method, e.code, f'HTTP {e.code}') from None
        except (urllib.error.URLError, OSError) as e:
            raise ConnectionError(f'no answer from the node at {self.url}: {getattr(e, "reason", e)}') from None
        r = json.loads(data, parse_float=Decimal)
        if r.get('error'):
            raise RPCError(method, r['error'].get('code'), r['error'].get('message'))
        return r['result']

    def w(self, method, *params, **kw):
        return self.call(method, *params, wallet=WATCH_WALLET, **kw)

    # ---------------------------------------------------------------- setup
    def chain(self):
        info = self.call('getblockchaininfo')
        return {'main': 'main', 'test': 'test', 'testnet4': 'test', 'signet': 'signet', 'regtest': 'regtest'}[info['chain']], info

    def ensure_watch_wallet(self):
        """Loads the watch-only wallet, creating it the first time. Returns True if it was created."""
        try:
            loaded = self.call('listwallets')
        except RPCError as e:
            if e.code == -32601:
                raise ConnectionError('le module wallet de Bitcoin Core est désactivé (disablewallet=1) : '
                                      'Ristretto en a besoin pour surveiller ses adresses') from None
            raise
        if WATCH_WALLET in loaded:
            return False
        try:
            self.call('loadwallet', WATCH_WALLET, True)
            return False
        except RPCError as e:
            if e.code not in (-18, -4) and 'not found' not in e.message.lower() and 'does not exist' not in e.message.lower():
                raise
        try:
            self.call('createwallet', WATCH_WALLET, True, True, '', False, True, True)
        except RPCError as e:
            if e.code == -4 and 'already exists' in e.message.lower():
                self.call('loadwallet', WATCH_WALLET, True)
                return False
            raise
        return True

    def import_addresses(self, items, timestamp='now'):
        """items: [(address, label)]. A timestamp in the past makes the node rescan the blocks since then."""
        if not items:
            return []
        reqs = []
        for addr, label in items:
            desc = self.call('getdescriptorinfo', f'addr({addr})')['descriptor']
            reqs.append({'desc': desc, 'timestamp': timestamp, 'label': label, 'watchonly': True})
        res = self.w('importdescriptors', reqs, timeout=3600)
        bad = [r for r in res if not r.get('success')]
        if bad:
            raise RPCError('importdescriptors', -1, json.dumps(bad[0].get('error', bad[0]), default=str))
        return res

    def import_scripts(self, items, timestamp='now'):
        """items: [(script hex, label)]: bare output scripts (the high-security vaults), watched as raw() descriptors."""
        if not items:
            return []
        reqs = []
        for script, label in items:
            desc = self.call('getdescriptorinfo', f'raw({script})')['descriptor']
            reqs.append({'desc': desc, 'timestamp': timestamp, 'label': label, 'watchonly': True})
        res = self.w('importdescriptors', reqs, timeout=3600)
        bad = [r for r in res if not r.get('success')]
        if bad:
            raise RPCError('importdescriptors', -1, json.dumps(bad[0].get('error', bad[0]), default=str))
        return res

    def scanning(self):
        info = self.w('getwalletinfo')
        s = info.get('scanning')
        return s if isinstance(s, dict) else None

    # ---------------------------------------------------------------- reads
    def unspent(self, addresses):
        if not addresses:
            return []
        return self.w('listunspent', 0, 9999999, addresses, True)

    def transactions(self, count=1000):
        return self.w('listtransactions', '*', count, 0, True)

    def wallet_tx(self, txid):
        return self.w('gettransaction', txid, True, True)

    def txout(self, txid, vout, mempool=True):
        return self.call('gettxout', txid, vout, mempool)

    def received_by(self, address, minconf=0):
        return sats(self.w('getreceivedbyaddress', address, minconf))

    def tip(self):
        return self.call('getblockcount')

    def block_time_at(self, height):
        return self.call('getblockheader', self.call('getblockhash', height))['time']

    def feerates(self):
        """sat/vB for a fast, normal and slow confirmation; None where the node has no estimate yet."""
        out = {}
        for name, blocks in (('rapide', 2), ('normal', 6), ('eco', 24)):
            try:
                r = self.call('estimatesmartfee', blocks, 'economical' if name == 'eco' else 'conservative')
                out[name] = max(1.0, float(r['feerate']) * 1e5) if 'feerate' in r else None
            except RPCError:
                out[name] = None
        return out

    # ---------------------------------------------------------------- writes
    def test_accept(self, raw_hex):
        return self.call('testmempoolaccept', [raw_hex])[0]

    def broadcast(self, raw_hex):
        return self.call('sendrawtransaction', raw_hex)
