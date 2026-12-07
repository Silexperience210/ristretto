"""Notifications on regtest, to a local stand-in for ntfy and Telegram: a payment arrives, is confirmed, a send is
signed, then stuck (the miner is told to leave it out), then confirmed; amounts hidden on request; tokens never sent
back to the page; a restored wallet does not replay its history.

    BITCOIN_BIN=/path/to/bitcoin/bin python3 -m unittest -v tests/test_notify.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, free_port  # noqa: E402
from pqwallet.engine import Wallet, WalletError  # noqa: E402
import pqwallet.node as nodemod  # noqa: E402

PASS = 'mot-de-passe-test'
GOT = []


class Sink(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        GOT.append({'path': self.path, 'title': self.headers.get('Title'), 'body': body.decode(),
                    'auth': self.headers.get('Authorization')})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{}')

    def log_message(self, *a):
        pass


def wait(pred, timeout=60, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError('timeout; got: ' + repr([(g['path'], g['title']) for g in GOT])[:600])


class Notify(unittest.TestCase):
    def test_all(self):
        port = free_port()
        srv = ThreadingHTTPServer(('127.0.0.1', port), Sink)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        os.environ['PQSB_TELEGRAM_API'] = f'http://127.0.0.1:{port}/tg'
        rt = Regtest()
        nodemod.WATCH_WALLET = 'watch-notify'
        try:
            w = Wallet(tempfile.mkdtemp(), rt.node, level=72)
            tok, words = w.new_words()
            w.create(PASS, token=tok)
            with self.assertRaises(WalletError):
                w.set_notify({'ntfy_url': 'ftp://x'})
            w.set_notify({'ntfy_url': f'http://127.0.0.1:{port}/ristretto-test', 'ntfy_token': 'secret-ntfy',
                          'telegram_token': '123:ABC', 'telegram_chat': '42'})
            ov = w.overview()['notify']
            self.assertEqual((ov['ntfy_token'], ov['telegram_token']), ('••••', '••••'))
            w.set_notify(dict(ov))                  # saved again from the page: the tokens stay
            self.assertEqual(w.state['settings']['notify']['ntfy_token'], 'secret-ntfy')
            res = w.test_notify()
            self.assertTrue(all(r['ok'] for r in res), res)
            GOT.clear()

            def titles():
                return [g['title'] or json.loads(g['body'])['text'].split('\n')[0] for g in GOT]

            r = w.receive_address()
            rt.pay(r['address'], 300_000)
            wait(lambda: (w.sync() or True) and any(g['title'] == 'Paiement reçu' for g in GOT))
            ntfy = [g for g in GOT if g['path'] == '/ristretto-test'][0]
            self.assertIn('0,00300000 BTC', ntfy['body'])
            self.assertEqual(ntfy['auth'], 'Bearer secret-ntfy')
            self.assertTrue(any(g['path'] == '/tg/bot123:ABC/sendMessage' for g in GOT))
            rt.mine(1)
            wait(lambda: (w.sync() or True) and any(g['title'] == 'Paiement confirmé et protégé' for g in GOT))
            # amounts hidden from now on
            c = dict(w.state['settings']['notify'], hide_amounts=True)
            w.set_notify(c)
            p = w.plan(rt.payer('getnewaddress'), amount=100_000, feerate=2)
            w.execute(p['id'], PASS)
            wait(lambda: w.job['state'] != 'running', 300)
            wait(lambda: any('sign' in (g['title'] or '') for g in GOT))
            signed = [g for g in GOT if g['title'] == 'Envoi signé et diffusé']
            self.assertTrue(signed)
            self.assertNotIn('BTC', signed[0]['body'])
            # the miner leaves it out for 6 blocks: "stuck"
            txid = w.job['legs'][0]['txid']
            rt.call('prioritisetransaction', txid, 0, -10_000_000)
            w.sync()
            rt.mine(7)
            wait(lambda: (w.sync() or True) and any(g['title'] == 'Envoi en attente' for g in GOT))
            rt.call('prioritisetransaction', txid, 0, 10_000_000)
            rt.mine(1)
            wait(lambda: (w.sync() or True) and any(g['title'] == 'Envoi confirmé' for g in GOT))
            n = len(GOT)
            w.sync()
            time.sleep(1)
            self.assertEqual(len(GOT), n)              # each thing told once

            # a restore does not replay the history
            GOT.clear()
            nodemod.WATCH_WALLET = 'watch-notify-2'
            w2 = Wallet(tempfile.mkdtemp(), rt.node, level=72)
            w2.create('autre-mot-de-passe', words=words, restore=True)
            w2.set_notify({'ntfy_url': f'http://127.0.0.1:{port}/ristretto-test'})
            wait(lambda: w2.restore_job['state'] != 'scanning', 120)
            w2.sync()
            time.sleep(1.5)
            self.assertEqual(GOT, [])
        finally:
            nodemod.WATCH_WALLET = 'ristretto-watch'
            rt.stop()
            srv.shutdown()


if __name__ == '__main__':
    unittest.main()
