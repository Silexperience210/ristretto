"""The wallet's web server: the page and a JSON API, on the machine that holds the wallet (on Umbrel, behind its
app proxy and login).

    python3 -m pqwallet.server [--port 3210] [--data DIR]

Environment: BITCOIN_RPC_HOST, BITCOIN_RPC_PORT, BITCOIN_RPC_USER, BITCOIN_RPC_PASS (or BITCOIN_RPC_COOKIE),
PQSB_DATA (the data folder), PQSB_LEVEL (80), PQSB_PRICE (on/off).

Every request that changes something must carry the header X-PQSB: 1, which a page of another site cannot send
without the browser asking this server first (and this server never says yes): no cross-site request can act.
"""
import argparse
import json
import mimetypes
mimetypes.add_type('application/manifest+json', '.webmanifest')
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION
from .engine import Wallet, WalletError, LEVELS
from .node import Node
from .price import Price

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'web')


class App:
    def __init__(self, wallet: Wallet, offline=False):
        self.w = wallet
        self.offline = offline
        self.stop = threading.Event()

    def start_background(self):
        def loop():
            last_tip = None
            while not self.stop.is_set():
                if self.offline:                      # the signer never talks to a node
                    self.stop.wait(5)
                    continue
                try:
                    if self.w.state:
                        tip = self.w.node.call('getbestblockhash')
                        busy = self.w.job and self.w.job['state'] == 'running'
                        if tip != last_tip or time.time() - self.w.last_sync > (15 if busy else 5):
                            self.w.sync()
                            last_tip = tip
                    else:
                        self.w.node_status()
                except Exception as e:
                    self.w.sync_error = str(e)
                self.stop.wait(2)

        def bench():
            try:
                if self.w.solver_path and not (self.w.state and (self.w.state.get('bench') or {}).get('rate')):
                    b = self.w.benchmark() if self.w.state else None
                    if b is None:
                        self.w._bench_pending = True
            except Exception:
                pass
        threading.Thread(target=loop, daemon=True).start()
        threading.Thread(target=bench, daemon=True).start()

    # ------------------------------------------------------------ API
    def get(self, path, q):
        w = self.w
        if path == '/api/status':
            st = {'version': VERSION, 'setup': bool(w.state), 'levels': LEVELS, 'level_default': w.level_default,
                  'node': w.node_status(), 'solver': bool(w.solver_path), 'offline': self.offline,
                  'mode': w.mode if w.state else None}
            return st
        if not w.state:
            raise WalletError('aucun wallet : crée-le ou restaure-le')
        if path == '/api/wallet':
            return w.overview()
        if path == '/api/receive':
            return {'receive': w.receive_address()}
        if path == '/api/fees':
            return w.feerates()
        if path == '/api/job':
            return {'job': w.job_view()}
        if path == '/api/audit':
            a = w.audit.view() if w.node else None
            return {'audit': a and {k: v for k, v in a.items() if k != 'sources'}}
        if path == '/api/vault124':
            return w.legacy_view()
        if path.startswith('/api/vault124/tx/'):
            _, which, i = path.rsplit('/', 2)
            if which not in ('deposit', 'spend'):
                raise KeyError(path)
            return {'hex': w.legacy_tx(_int(i), which)}
        if path.startswith('/api/request/'):
            return w.request_file(path.rsplit('/', 1)[1])
        if path == '/api/signer/pack':
            return w.export_pack()
        if path == '/api/signer/result':
            if not getattr(w, 'signed_result', None):
                raise WalletError('aucun fichier signé pour l’instant')
            return w.signed_result
        if path.startswith('/api/vault/'):
            try:
                i = int(path.rsplit('/', 1)[1])
            except ValueError:
                raise WalletError('coffre inconnu')
            return w.vault(i)
        raise KeyError(path)

    def post(self, path, b):
        w = self.w
        if path == '/api/words/new':
            token, words = w.new_words()
            return {'token': token, 'words': words.split()}
        if path == '/api/create':
            w.create(b.get('password', ''), words=b.get('words'), token=b.get('token'), level=b.get('level'))
            threading.Thread(target=self._bench_after_create, daemon=True).start()
            return {'ok': True}
        if path == '/api/signer/create':
            w.create_signer(b.get('password', ''), b.get('network', ''), words=b.get('words'), token=b.get('token'),
                            restore=bool(b.get('restore')), level=b.get('level'))
            threading.Thread(target=self._bench_after_create, daemon=True).start()
            return {'ok': True}
        if path == '/api/watch/create':
            w.create_watch(b.get('pack'))
            return {'ok': True}
        if path == '/api/restore':
            w.create(b.get('password', ''), words=b.get('words', ''), restore=True, level=b.get('level'))
            threading.Thread(target=self._bench_after_create, daemon=True).start()
            return {'ok': True}
        if not w.state:
            raise WalletError('aucun wallet')
        if path == '/api/receive/more':
            return {'fresh': w.more_addresses(b.get('password', ''))}
        if path == '/api/receive/new':
            return {'receive': w.receive_address(fresh=True)}
        if path == '/api/plan':
            amt = b.get('amount')
            return w.plan(b.get('to', ''), amount=int(amt) if amt not in (None, '') else None,
                          feerate=b.get('feerate'), send_all=bool(b.get('all')))
        if path == '/api/send':
            return {'job': _strip(w.execute(b.get('plan', ''), b.get('password', '')))}
        if path == '/api/cancel':
            w.cancel()
            return {'job': w.job_view()}
        if path == '/api/reveal':
            return {'words': w.reveal_words(b.get('password', '')).split()}
        if path == '/api/settings':
            return w.set_settings(fee=b.get('fee'))
        if path == '/api/sync':
            w.sync()
            return w.overview()
        if path == '/api/benchmark':
            return w.benchmark()
        if path == '/api/signer/inspect':
            return w.inspect_request(b.get('request'))
        if path == '/api/signer/sign':
            return {'job': _strip(w.sign_request(b.get('request'), b.get('password', '')))}
        if path == '/api/watch/pack':
            return w.import_pack(b.get('pack'))
        if path == '/api/watch/request':
            return w.export_request(b.get('plan', ''))
        if path == '/api/watch/import':
            return w.import_signed(b.get('signed'))
        if path == '/api/watch/cancel':
            w.cancel_request(b.get('id', ''))
            return {'ok': True}
        if path == '/api/bump':
            return w.plan_bump(_int(b.get('vault')), b.get('feerate'))
        if path == '/api/audit/start':
            y = b.get('since_year')
            return {'audit': _noisy(w.audit_start(b.get('text', ''), bool(b.get('full')), int(y) if y else None))}
        if path == '/api/audit/cancel':
            w.audit.cancel()
            return {'ok': True}
        if path == '/api/audit/psbt':
            return w.audit_psbt(list(b.get('outpoints') or []), b.get('feerate'))
        if path == '/api/audit/finalize':
            return w.audit_finalize(b.get('psbt', ''))
        if path == '/api/notify':
            from .notify import public_view
            return public_view(w.set_notify(b.get('config') or {}))
        if path == '/api/notify/test':
            return {'results': w.test_notify()}
        if path == '/api/discard':
            w.discard(_int(b.get('vault')))
            return {'ok': True}
        if path == '/api/vault124/enable':
            return w.legacy_enable(b.get('password', ''))
        if path == '/api/vault124/deposit':
            amt = b.get('amount')
            return w.plan_legacy_deposit(amount=int(amt) if amt not in (None, '') else None, feerate=b.get('feerate'),
                                         whole=bool(b.get('whole')))
        if path == '/api/vault124/withdraw':
            return w.plan_legacy_spend(_int(b.get('i')), b.get('to') or '', b.get('feerate'))
        if path == '/api/vault124/resubmit':
            which = b.get('which') or 'spend'
            if which not in ('deposit', 'spend'):
                raise WalletError('quoi renvoyer : deposit ou spend')
            return {'receipt': w.legacy_resubmit(_int(b.get('i')), which)}
        if path == '/api/rebroadcast':
            return {'txid': w.rebroadcast(_int(b.get('vault')))}
        raise KeyError(path)

    def _bench_after_create(self):
        try:
            if self.w.solver_path and not (self.w.state.get('bench') or {}).get('rate'):
                self.w.benchmark()
        except Exception:
            pass


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        raise WalletError('numéro de coffre invalide')


def _noisy(a):
    return {k: v for k, v in a.items() if k != 'sources'} if a else a


def _strip(job):
    return {k: v for k, v in job.items() if k != 'plan'} if job else job


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = 'Ristretto'

        def log_message(self, fmt, *a):
            if os.environ.get('PQSB_LOG'):
                super().log_message(fmt, *a)

        def _send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self'; connect-src 'self'; frame-ancestors 'self'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _api(self, fn):
            try:
                out = fn()
                self._send(200, out)
            except WalletError as e:
                self._send(400, {'error': str(e)})
            except KeyError as e:
                self._send(404, {'error': f'inconnu : {e}'})
            except (ValueError, TypeError) as e:
                self._send(400, {'error': f'requête invalide : {e}'})
            except (ConnectionError, OSError) as e:
                self._send(503, {'error': f'nœud injoignable : {e}'})
            except Exception as e:
                traceback.print_exc()
                self._send(500, {'error': f'erreur interne : {e}'})

        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path.startswith('/api/'):
                return self._api(lambda: app.get(path, None))
            if path in ('/', '/index.html'):
                path = '/index.html'
            full = os.path.realpath(os.path.join(WEB, path.lstrip('/')))
            if not full.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(full):
                full = os.path.join(WEB, 'index.html')
            ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
            if full.endswith('.js'):
                ctype = 'text/javascript'
            with open(full, 'rb') as f:
                self._send(200, f.read(), ctype + ('; charset=utf-8' if ctype.startswith('text') else ''))

        def do_POST(self):
            path = self.path.split('?', 1)[0]
            if self.headers.get('X-PQSB') != '1':
                return self._send(403, {'error': 'en-tête X-PQSB manquant'})
            n = int(self.headers.get('Content-Length') or 0)
            if n > 4_000_000:          # a signature request or a signed file of 20 transactions fits
                return self._send(413, {'error': 'requête trop grande'})
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                return self._send(400, {'error': 'JSON invalide'})
            if not isinstance(body, dict):
                return self._send(400, {'error': 'objet JSON attendu'})
            self._api(lambda: app.post(path, body))

    return H


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default=os.environ.get('PQSB_HOST', '127.0.0.1'))   # the image sets 0.0.0.0 (behind Umbrel's proxy)
    ap.add_argument('--port', type=int, default=int(os.environ.get('PQSB_PORT', '3210')))
    ap.add_argument('--data', default=os.environ.get('PQSB_DATA', os.path.expanduser('~/.ristretto')))
    ap.add_argument('--level', type=int, default=int(os.environ.get('PQSB_LEVEL', '80')))
    ap.add_argument('--test-limits', action='store_true', help='regtest only: almost no security, for tests')
    ap.add_argument('--offline', action='store_true',
                    help='the offline signer: holds the phrase, never talks to a node; keep this computer off the network')
    a = ap.parse_args(argv)
    wallet = Wallet(a.data, None if a.offline else Node.from_env(), level=a.level, test_limits=a.test_limits,
                    price=None if a.offline else Price())
    wallet.store.hold()
    app = App(wallet, offline=a.offline)
    app.start_background()
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    print(f'Ristretto {VERSION}{" (signataire hors ligne)" if a.offline else ""} on http://{a.host}:{a.port}  data={a.data}', flush=True)
    try:
        srv.serve_forever()
    finally:
        app.stop.set()


if __name__ == '__main__':
    main()
