"""Version 1.1 in a real browser (Chromium, phone size), with real files downloaded and chosen again:
  1. offline signing: a signer server (--offline, no node) and a read-only Umbrel server, each in its own page:
     create the phrase on the signer, export the pack, create the read-only wallet from it, receive, plan a send,
     export the request, sign it on the signer, download the signed file, import it on the Umbrel: broadcast.
  2. a full wallet: exposure audit of another wallet, migration PSBT downloaded, signed by that wallet, pasted back.
  3. a send stuck at 1 sat/vB, sped up from its vault's page.
  4. notifications to a local stand-in for ntfy, with a test.
Screenshots go to --shots.   python3 tests/ui_more.py [--shots DIR]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, free_port, sats  # noqa: E402
from playwright.sync_api import sync_playwright, expect  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--shots', default='/tmp/ristretto-more')
a = ap.parse_args()
os.makedirs(a.shots, exist_ok=True)
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app')
PASS = 'correct-horse-9'
GOT = []


class Sink(BaseHTTPRequestHandler):
    def do_POST(self):
        GOT.append(self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode())
        self.send_response(200)
        self.end_headers()

    def log_message(self, *x):
        pass


rt = Regtest()
procs = []


def server(name, offline=False, level='72'):
    port = free_port()
    env = dict(os.environ, BITCOIN_RPC_HOST='127.0.0.1', BITCOIN_RPC_PORT=str(rt.port), BITCOIN_RPC_USER=rt.user,
               BITCOIN_RPC_PASS=rt.password, PQSB_PRICE='off', PQSB_DATA=tempfile.mkdtemp(prefix=name + '-'),
               PQSB_LEVEL=level, PQSB_WATCH_WALLET=f'watch-{name}')
    args = [sys.executable, '-m', 'pqwallet.server', '--port', str(port)] + (['--offline'] if offline else [])
    p = subprocess.Popen(args, cwd=APP, env=env, stdout=subprocess.DEVNULL, stderr=open(f'/tmp/ristretto-{name}.log', 'w'))
    procs.append(p)
    import urllib.request
    for _ in range(80):
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{port}/api/status', timeout=2)
            break
        except Exception:
            time.sleep(0.25)
    return f'http://127.0.0.1:{port}/'


errors = []
try:
    sink_port = free_port()
    sink = ThreadingHTTPServer(('127.0.0.1', sink_port), Sink)
    threading.Thread(target=sink.serve_forever, daemon=True).start()
    signer_url, umbrel_url, hot_url = server('signer', offline=True), server('umbrel'), server('hot')
    dl = tempfile.mkdtemp(prefix='usb-')

    with sync_playwright() as pw:
        b = pw.chromium.launch()

        def page(url):
            ctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, accept_downloads=True)
            pg = ctx.new_page()
            pg.on('pageerror', lambda e: errors.append(f'{url}: {e}'))
            pg.on('console', lambda m: m.type == 'error' and '400 (Bad Request)' not in m.text and errors.append(f'{url}: {m.text}'))
            pg.goto(url)
            return pg

        def shot(pg, name):
            pg.screenshot(path=os.path.join(a.shots, name + '.png'), full_page=True)

        def save(pg, click):
            with pg.expect_download() as d:
                click()
            path = os.path.join(dl, d.value.suggested_filename)
            d.value.save_as(path)
            return path

        def choose(pg, click, path):
            with pg.expect_file_chooser() as fc:
                click()
            fc.value.set_files(path)

        def create(pg, offline):
            pg.get_by_role('button', name='Créer la phrase secrète' if offline else 'Créer un wallet', exact=True).click()
            pg.fill('input[name=p1]', PASS)
            pg.fill('input[name=p2]', PASS)
            if offline:
                pg.select_option('select[name=network]', 'regtest')
            pg.get_by_role('button', name='Continuer').click()
            expect(pg.locator('.words li')).to_have_count(24)
            words = [t.strip() for t in pg.locator('.words li').all_inner_texts()]
            pg.locator('#ok').check()
            pg.get_by_role('button', name='Vérifier ma copie').click()
            ins = pg.locator('form input')
            for k in range(ins.count()):
                ins.nth(k).fill(words[int(ins.nth(k).get_attribute('name')[1:])])
            pg.get_by_role('button', name='Créer le wallet').click()
            return words

        # ================================================== 1. offline signing
        sg = page(signer_url)
        expect(sg.get_by_role('heading', name='Signataire hors ligne')).to_be_visible()
        shot(sg, '01-signataire-bienvenue')
        create(sg, offline=True)
        expect(sg.get_by_text('Garde cet ordinateur hors ligne')).to_be_visible(timeout=30000)
        fp = sg.locator('.mono-amount').inner_text().strip()
        shot(sg, '02-signataire-accueil')
        pack = save(sg, lambda: sg.get_by_role('button', name='Exporter les adresses').click())

        um = page(umbrel_url)
        um.get_by_role('button', name='Créer un wallet en lecture seule').click()
        choose(um, lambda: um.get_by_role('button', name='Choisir le paquet d’adresses').click(), pack)
        expect(um.get_by_text('lecture seule').first).to_be_visible(timeout=30000)
        um.locator('.nav').get_by_role('button', name='Recevoir').click()
        addr = um.locator('#addr').inner_text().replace(' ', '').replace('\n', '')
        rt.pay(addr, 400_000)
        rt.mine(1)
        expect(um.get_by_text('Reçu et protégé')).to_be_visible(timeout=30000)
        um.locator('.nav').get_by_role('button', name='Envoyer').click()
        um.fill('input[name=to]', rt.payer('getnewaddress'))
        um.fill('input[name=amount]', '0,001')
        um.fill('input[name=custom]', '3')
        um.get_by_role('button', name='Vérifier l’envoi').click()
        expect(um.get_by_role('button', name='Exporter la demande de signature')).to_be_visible()
        shot(um, '03-umbrel-recap-hors-ligne')
        req = save(um, lambda: um.get_by_role('button', name='Exporter la demande de signature').click())
        expect(um.get_by_role('heading', name='Demandes de signature')).to_be_visible()

        sg.locator('.nav').get_by_role('button', name='Signer').click()
        choose(sg, lambda: sg.get_by_role('button', name='Choisir la demande').click(), req)
        expect(sg.get_by_text('Transaction de financement relue ici')).to_be_visible()
        shot(sg, '04-signataire-verifie')
        sg.fill('input[name=password]', PASS)
        sg.locator('form').get_by_role('button', name='Signer', exact=True).click()
        expect(sg.get_by_role('button', name='Télécharger le fichier signé')).to_be_visible(timeout=600000)
        shot(sg, '05-signataire-signe')
        signed = save(sg, lambda: sg.get_by_role('button', name='Télécharger le fichier signé').click())

        choose(um, lambda: um.get_by_role('button', name='Importer le fichier signé').click(), signed)
        expect(um.locator('h3', has_text='diffusée')).to_be_visible(timeout=30000)
        shot(um, '06-umbrel-diffusee')
        rt.mine(1)
        um.get_by_role('button', name='Retour').click()
        expect(um.locator('.item').filter(has_text='1 confirmation').first).to_be_visible(timeout=30000)
        assert fp == json.load(open(pack))['fingerprint']

        # ================================================== 2. audit and migration, in a full wallet
        rt.call('createwallet', 'victim')
        v = lambda m, *x: rt.call(m, *x, wallet='victim')
        tr_addr = v('getnewaddress', '', 'bech32m')
        rt.pay(tr_addr, 600_000)
        rt.pay(v('getnewaddress', '', 'bech32'), 150_000)
        rt.mine(1)
        descs = '\n'.join(d['desc'] for d in v('listdescriptors')['descriptors'])
        hot = page(hot_url)
        create(hot, offline=False)
        expect(hot.get_by_text('Aucun coffre approvisionné')).to_be_visible(timeout=60000)
        hot.get_by_text('Tes autres wallets sont-ils exposés ?').click()
        hot.fill('textarea[name=text]', descs)
        shot(hot, '07-audit-formulaire')
        hot.get_by_role('button', name='Lancer l’audit').click()
        expect(hot.get_by_text('Mettre à l’abri')).to_be_visible(timeout=120000)
        expect(hot.locator('.tag', has_text='exposée')).to_have_count(1)
        shot(hot, '08-audit-resultat')
        hot.fill('input[name=fee]', '4')
        hot.get_by_role('button', name='Préparer la transaction de migration').click()
        expect(hot.get_by_text('Rapporte la PSBT signée')).to_be_visible(timeout=30000)
        shot(hot, '09-audit-migration')
        psbt_file = save(hot, lambda: hot.get_by_role('button', name='Télécharger .psbt').click())
        import base64
        raw = open(psbt_file, 'rb').read()
        assert raw[:5] == b'psbt\xff'
        signed_psbt = v('walletprocesspsbt', base64.b64encode(raw).decode())['psbt']
        hot.fill('textarea[name=psbt]', signed_psbt)
        hot.get_by_role('button', name='Diffuser').click()
        expect(hot.locator('h3', has_text='Migration diffusée')).to_be_visible(timeout=30000)
        shot(hot, '10-audit-diffusee')
        rt.mine(1)

        # ================================================== 3. speed-up
        hot.get_by_role('button', name='Retour').click()
        expect(hot.get_by_text('1 coffre protégé')).to_be_visible(timeout=30000)
        hot.locator('.nav').get_by_role('button', name='Envoyer').click()
        hot.fill('input[name=to]', rt.payer('getnewaddress'))
        hot.fill('input[name=amount]', '0,002')
        hot.fill('input[name=custom]', '1')
        hot.get_by_role('button', name='Vérifier l’envoi').click()
        hot.fill('input[name=password]', PASS)
        hot.get_by_role('button', name='Signer et envoyer').click()
        expect(hot.get_by_role('heading', name='Envoyé')).to_be_visible(timeout=600000)
        hot.get_by_role('button', name='Terminé').click()
        hot.locator('.nav').get_by_role('button', name='Coffres').click()
        hot.locator('.item').filter(has_text='dépense en cours').first.click()
        hot.get_by_role('button', name='Accélérer cet envoi').click()
        hot.fill('.sheet input[name=fee]', '25')
        hot.locator('.sheet').get_by_role('button', name='Calculer').click()
        expect(hot.get_by_role('heading', name='Accélérer l’envoi')).to_be_visible()
        shot(hot, '11-acceleration')
        hot.fill('input[name=password]', PASS)
        hot.get_by_role('button', name='Signer et accélérer').click()
        expect(hot.get_by_role('heading', name='Envoyé')).to_be_visible(timeout=600000)
        mem = rt.call('getrawmempool', True)
        child = [t for t, e in mem.items() if e['depends']]
        assert child, mem
        e = mem[child[0]]
        rate = sats(e['fees']['ancestor']) / e['ancestorsize']
        assert rate >= 24.9, rate
        rt.mine(1)

        # ================================================== 4. notifications
        hot.get_by_role('button', name='Terminé').click()
        hot.get_by_role('button', name='Réglages').click()
        hot.fill('input[name=ntfy_url]', f'http://127.0.0.1:{sink_port}/ristretto-ui')
        hot.get_by_role('button', name='Envoyer un test').click()
        expect(hot.locator('#toast')).to_contain_text('Notification envoyée', timeout=20000)
        shot(hot, '12-notifications')
        assert any('Notification de test' in g for g in GOT), GOT
        b.close()
    print(json.dumps({'ok': not errors, 'errors': errors[:5], 'package_rate': round(rate, 2)}))
finally:
    for p in procs:
        p.terminate()
    rt.stop()
