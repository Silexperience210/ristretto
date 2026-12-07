"""What goes wrong on purpose: crashes at every step of a send, a payment to a spent vault, dust, a node that fails, a
sync hammered during a signature, hostile API calls, and a fuzz of the payment planner.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_adversarial.py
"""
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, sats, free_port  # noqa: E402
from pqwallet import bip39, derive  # noqa: E402
from pqwallet.engine import Wallet, WalletError  # noqa: E402
import pqwallet.node as nodemod  # noqa: E402

PASS = 'mot-de-passe-test'
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app')


def wait(pred, timeout=60, step=0.3):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout')


# ==================================================================== the planner, without a node
class PlannerFuzz(unittest.TestCase):
    """Thousands of random wallets and payments: every plan pays exactly what was asked, every satoshi of every vault
    is accounted for, no output is dust, no vault is used twice, and "insufficient" is only said when it is true."""

    def test_fuzz(self):
        root = derive.root_key(bip39.to_seed(bip39.from_entropy(bytes(32))))
        locks = [derive.derive_lock(root, 'regtest', 64, i) for i in range(10)]
        infos = [derive.public_info(l, 'regtest') for l in locks]

        class Stub:
            def feerates(self):
                return {'rapide': 5.0, 'normal': 3.0, 'eco': 2.0}
        w = Wallet(tempfile.mkdtemp(), Stub(), solver_path='')
        dest = 'bcrt1qe6aqts0s89ayceqcy46p9qkkc4sc04nspwxzlchhqmdftjzfh7ys8ldn8s'
        rng = random.Random(7)
        plans = false_short = 0
        for case in range(5000):
            n = rng.randint(1, 6)
            vaults = []
            for i in range(10):
                v = {'i': i, 'level': 64, 'role': None, 'seen': i < n, **infos[i], 'extra': [],
                     'funding': None}
                if i < n:
                    v['role'] = 'receive'
                    v['funding'] = {'txid': f'{i:064x}', 'vout': 0, 'amount': rng.choice(
                        [rng.randint(2_000, 20_000), rng.randint(20_000, 2_000_000), rng.randint(1_000, 5_000_000)]),
                        'confs': 2, 'height': 1, 'time': 1}
                vaults.append(v)
            w.state = {'network': 'regtest', 'test_limits': False, 'settings': {'level': 64, 'fee': 'normal'},
                       'vaults': vaults, 'bench': None}
            fr = rng.choice([1.0, 2.0, 7.5, 30.0, 120.0])
            coins = w.spendable()
            most = sum(max(0, v['funding']['amount'] - __import__('math').ceil(derive.spend_vsize(v['witness'], [bytes.fromhex(infos[0]['spk'])]) * fr)) for v in coins)
            send_all = rng.random() < 0.1
            amount = rng.randint(330, max(331, int(most * 1.2) + 1000))
            try:
                p = w.plan(dest, amount=None if send_all else amount, feerate=fr, send_all=send_all)
            except WalletError as e:
                if not send_all and amount <= most - 4000 * len(coins) and 'insuffisant' in str(e):
                    false_short += 1
                continue
            plans += 1
            used = [l['vault'] for l in p['legs']]
            self.assertEqual(len(used), len(set(used)))
            if not send_all:
                self.assertEqual(sum(l['amount'] for l in p['legs']), amount)
            for l in p['legs']:
                v = vaults[l['vault']]
                self.assertEqual(l['amount'] + (l['change'] or 0) + l['fee'] + l['absorbed'], v['funding']['amount'])
                self.assertGreaterEqual(l['amount'], 330)
                self.assertGreaterEqual(l['fee'], l['vsize'] * fr - 1e-6)
                if l['change'] is not None:
                    self.assertGreaterEqual(l['change'], 546)
                # what is absorbed: a change under the floor, plus the change output it saves (43 vB)
                self.assertLessEqual(l['absorbed'], max(546, fr * 1100) + 43 * fr + 1)
        print(f'\n  {plans} plans checked, {false_short} payments refused although clearly affordable', flush=True)
        self.assertEqual(false_short, 0)


# ==================================================================== on a node
class Adversarial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = Regtest()

    @classmethod
    def tearDownClass(cls):
        cls.rt.stop()

    def new_wallet(self, name, level=72):
        nodemod.WATCH_WALLET = f'watch-{name}'
        self.addCleanup(lambda: setattr(nodemod, 'WATCH_WALLET', 'ristretto-watch'))
        w = Wallet(tempfile.mkdtemp(prefix=f'pqsb-{name}-'), self.rt.node, level=level)
        tok, words = w.new_words()
        w.create(PASS, token=tok)
        return w

    def fund(self, w, amount, mine=True):
        r = w.receive_address()
        self.rt.pay(r['address'], amount)
        if mine:
            self.rt.mine(1)
        wait(lambda: (w.sync() or True) and w.state['vaults'][r['i']].get('seen')
             and (not mine or w.status_of(w.state['vaults'][r['i']]) == 'protected'), 30)
        return w.state['vaults'][r['i']]

    def send(self, w, amount, expect='done'):
        p = w.plan(self.rt.payer('getnewaddress'), amount=amount, feerate=2)
        w.execute(p['id'], PASS)
        wait(lambda: w.job['state'] != 'running', timeout=1800, step=0.3)
        self.assertEqual(w.job['state'], expect, w.job.get('error'))
        return p

    def test_crash_before_node_test(self):
        """The app stops after signing, before the node saw anything: nothing left the machine, the vault may sign
        again once the spend is forgotten."""
        w = self.new_wallet('crash1')
        v = self.fund(w, 300_000)
        real = w.node.test_accept
        w.node.test_accept = lambda raw: (_ for _ in ()).throw(ConnectionError('node gone'))
        self.send(w, 50_000, expect='error')
        w.node.test_accept = real
        self.assertEqual(w.status_of(v), 'signed')
        self.assertFalse(v['spend']['revealed'])
        self.assertNotIn(v['spend']['txid'], self.rt.call('getrawmempool'))
        with self.assertRaises(WalletError):
            w.plan(self.rt.payer('getnewaddress'), amount=50_000, feerate=2)      # not spendable while signed
        w.discard(v['i'])
        self.assertEqual(w.status_of(v), 'protected')
        self.send(w, 50_000)
        self.rt.mine(1)
        wait(lambda: (w.sync() or True) and w.status_of(v) == 'spent', 30)

    def test_crash_during_broadcast(self):
        """The broadcast fails after the spend was marked revealed: the vault never signs again, never forgets that
        spend, and can only broadcast the very same transaction."""
        w = self.new_wallet('crash2')
        v = self.fund(w, 300_000)
        real = w.node.broadcast
        w.node.broadcast = lambda raw: (_ for _ in ()).throw(ConnectionError('cut during sendrawtransaction'))
        self.send(w, 60_000, expect='error')
        w.node.broadcast = real
        self.assertTrue(v['spend']['revealed'])
        txid = v['spend']['txid']
        self.assertEqual(w.status_of(v), 'signed')
        with self.assertRaises(WalletError):
            w.discard(v['i'])
        self.assertNotIn(v, w.spendable())
        self.assertEqual(w.rebroadcast(v['i']), txid)
        self.rt.mine(1)
        wait(lambda: (w.sync() or True) and w.status_of(v) == 'spent', 30)
        self.assertEqual(v['spend']['txid'], txid)

    def test_payment_to_spent_vault_and_dust(self):
        w = self.new_wallet('reuse')
        v = self.fund(w, 200_000)
        self.send(w, 30_000)
        self.rt.mine(1)
        wait(lambda: (w.sync() or True) and w.status_of(v) == 'spent', 30)
        self.rt.pay(v['address'], 25_000)            # someone pays an address that was already spent
        self.rt.mine(1)
        wait(lambda: (w.sync() or True) and len(v['extra']) == 1, 30)
        ov = w.overview()
        self.assertEqual(ov['balance']['locked'], 25_000)
        self.assertNotIn(v, w.spendable())
        d = self.fund(w, 1_000)                       # less than its own spend costs at 1 sat/vB
        self.assertTrue(w.too_small(d))
        self.assertNotIn(d, w.spendable())
        self.assertEqual(w.overview()['balance']['small'], 1_000)

    def test_sync_hammered_while_signing(self):
        w = self.new_wallet('hammer', level=80)
        self.fund(w, 400_000)
        errors, stop = [], threading.Event()

        def hammer():
            while not stop.is_set():
                try:
                    w.sync()
                    w.overview()
                    if w.sync_error:
                        errors.append(w.sync_error)
                except Exception as e:
                    errors.append(repr(e))
        ts = [threading.Thread(target=hammer) for _ in range(3)]
        for t in ts:
            t.start()
        try:
            self.send(w, 100_000)
        finally:
            stop.set()
            for t in ts:
                t.join()
        self.assertEqual(errors, [])
        json.dumps(w.state)                           # the saved state is whole

    def test_create_when_node_fails(self):
        nodemod.WATCH_WALLET = 'watch-failing'
        self.addCleanup(lambda: setattr(nodemod, 'WATCH_WALLET', 'ristretto-watch'))
        d = tempfile.mkdtemp()
        w = Wallet(d, self.rt.node, level=72)
        tok, _ = w.new_words()
        real = w.node.import_addresses
        w.node.import_addresses = lambda *a: (_ for _ in ()).throw(ConnectionError('node gone'))
        with self.assertRaises(ConnectionError):
            w.create(PASS, token=tok)
        self.assertEqual(sorted(os.listdir(d)), ['.lock', 'jobs'] if os.path.exists(os.path.join(d, '.lock')) else ['jobs'])
        w.node.import_addresses = real
        w2 = Wallet(d, self.rt.node, level=72)
        tok, _ = w2.new_words()
        w2.create(PASS, token=tok)
        self.assertTrue(w2.store.exists())

    def test_kill_during_search(self):
        """kill -9 of the app in the middle of a level-80 search: the solver's job files (secrets) are gone at the next
        start, the vault is untouched, and it signs normally afterwards."""
        nodemod.WATCH_WALLET = 'watch-kill'
        self.addCleanup(lambda: setattr(nodemod, 'WATCH_WALLET', 'ristretto-watch'))
        data = tempfile.mkdtemp(prefix='pqsb-kill-')
        port = free_port()
        env = dict(os.environ, BITCOIN_RPC_HOST='127.0.0.1', BITCOIN_RPC_PORT=str(self.rt.port),
                   BITCOIN_RPC_USER=self.rt.user, BITCOIN_RPC_PASS=self.rt.password, PQSB_PRICE='off',
                   PQSB_DATA=data, PQSB_LEVEL='80')
        # the server uses the default watch wallet name; give it its own node wallet by a fresh regtest-wide name
        env['PQSB_WATCH_WALLET'] = 'watch-kill'

        def start():
            p = subprocess.Popen([sys.executable, '-m', 'pqwallet.server', '--port', str(port)], cwd=APP, env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            wait(lambda: _get(port, '/api/status') is not None, 20)
            return p
        p = start()
        try:
            tok = _post(port, '/api/words/new', {})['token']
            _post(port, '/api/create', {'token': tok, 'password': PASS})
            addr = _get(port, '/api/receive')['receive']['address']
            self.rt.pay(addr, 500_000)
            self.rt.mine(1)
            wait(lambda: _get(port, '/api/wallet')['balance']['available'] == 500_000, 30)
            plan = _post(port, '/api/plan', {'to': self.rt.payer('getnewaddress'), 'amount': 100_000, 'feerate': 2})
            _post(port, '/api/send', {'plan': plan['id'], 'password': PASS})
            wait(lambda: (_get(port, '/api/job')['job']['legs'][0]['step'] == 'search'
                          and os.listdir(os.path.join(data, 'jobs'))), 20, 0.05)
            os.killpg(p.pid, signal.SIGKILL)          # the app and its solver, at once
            p.wait()
            leftover = os.listdir(os.path.join(data, 'jobs'))
            p = start()
            self.assertEqual(os.listdir(os.path.join(data, 'jobs')), [], f'left before restart: {leftover}')
            vs = _get(port, '/api/wallet')['vaults']
            self.assertEqual([v['status'] for v in vs if v['funding']], ['protected'])
            plan = _post(port, '/api/plan', {'to': self.rt.payer('getnewaddress'), 'amount': 100_000, 'feerate': 2})
            _post(port, '/api/send', {'plan': plan['id'], 'password': PASS})
            wait(lambda: _get(port, '/api/job')['job']['state'] != 'running', 1800, 1)
            self.assertEqual(_get(port, '/api/job')['job']['state'], 'done')
        finally:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait()

    def test_hostile_api(self):
        nodemod.WATCH_WALLET = 'watch-api'
        self.addCleanup(lambda: setattr(nodemod, 'WATCH_WALLET', 'ristretto-watch'))
        from http.server import ThreadingHTTPServer
        from pqwallet.server import App, make_handler
        w = Wallet(tempfile.mkdtemp(), self.rt.node, level=72)
        tok, _ = w.new_words()
        w.create(PASS, token=tok)
        port = free_port()
        srv = ThreadingHTTPServer(('127.0.0.1', port), make_handler(App(w)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = f'http://127.0.0.1:{port}'

        def raw(method, path, body=None, headers=None):
            req = urllib.request.Request(base + path, body, headers or {}, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        h = {'X-PQSB': '1', 'Content-Type': 'application/json'}
        self.assertEqual(raw('POST', '/api/reveal', b'{"password":"x"}', {'Content-Type': 'application/json'})[0], 403)
        self.assertEqual(raw('POST', '/api/reveal', b'[1,2]', h)[0], 400)
        self.assertEqual(raw('POST', '/api/reveal', b'{nope', h)[0], 400)
        self.assertEqual(raw('GET', '/api/vault/-1')[0], 400)
        self.assertEqual(raw('GET', '/api/vault/abc')[0], 400)
        self.assertEqual(raw('POST', '/api/discard', b'{"vault":-1}', h)[0], 400)
        self.assertEqual(raw('POST', '/api/plan', b'{"to":"<img src=x onerror=alert(1)>","amount":"5000"}', h)[0], 400)
        self.assertEqual(raw('POST', '/api/plan', b'{"to":"bcrt1q","amount":"abc"}', h)[0], 400)
        st, body = raw('GET', '/../../../../etc/passwd')
        self.assertEqual(st, 200)
        self.assertIn(b'<!doctype html>', body)
        # a body announced too big is refused before it is read
        import http.client
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        c.putrequest('POST', '/api/reveal')
        c.putheader('X-PQSB', '1')
        c.putheader('Content-Length', '4000001')
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        c.close()
        st, body = raw('GET', '/api/status')
        self.assertNotIn(b'words', body)
        _, page = raw('GET', '/')
        # three wrong passwords at the same time take three seconds: no fast guessing
        t = time.time()
        ths = [threading.Thread(target=raw, args=('POST', '/api/reveal', b'{"password":"faux"}', h)) for _ in range(3)]
        for x in ths:
            x.start()
        for x in ths:
            x.join()
        self.assertGreaterEqual(time.time() - t, 2.9)
        st, body = raw('POST', '/api/reveal', json.dumps({'password': PASS}).encode(), h)
        self.assertEqual((st, len(json.loads(body)['words'])), (200, 24))
        self.assertEqual(raw('POST', '/api/receive/more', b'{"password":"faux"}', h)[0], 400)
        st, body = raw('POST', '/api/receive/more', json.dumps({'password': PASS}).encode(), h)
        self.assertEqual(st, 200)
        self.assertGreaterEqual(json.loads(body)['fresh'], 20)


def _get(port, path):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=30) as r:
            return json.load(r)
    except Exception:
        return None


def _post(port, path, body):
    req = urllib.request.Request(f'http://127.0.0.1:{port}{path}', json.dumps(body).encode(),
                                 {'X-PQSB': '1', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


if __name__ == '__main__':
    unittest.main()
