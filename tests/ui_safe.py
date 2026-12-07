"""Version 1.2 in a real browser. First the installable app (manifest, service worker) and the QR reader (a photo of a
BIP21 code fills the send form). Then the 124-bit vault (Chromium, phone size), against a regtest node with mainnet relay rules and a
local stand-in for MARA's Slipstream whose "miner" mines what it is handed (generateblock):
create a wallet, receive, open the 124-bit vault, deposit, mined by the miner, withdraw to an outside address, mined.
Screenshots go to --shots.   python3 tests/ui_safe.py [--shots DIR]
"""
import argparse
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Regtest, free_port, sats  # noqa: E402
from test_highsec import FakeSlipstream  # noqa: E402
from playwright.sync_api import sync_playwright, expect  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--shots', default='/tmp/ristretto-safe')
a = ap.parse_args()
os.makedirs(a.shots, exist_ok=True)
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app')
PASS = 'correct-horse-9'

rt = Regtest()
slip = FakeSlipstream()
port = free_port()
env = dict(os.environ, BITCOIN_RPC_HOST='127.0.0.1', BITCOIN_RPC_PORT=str(rt.port), BITCOIN_RPC_USER=rt.user,
           BITCOIN_RPC_PASS=rt.password, PQSB_PRICE='off', PQSB_DATA=tempfile.mkdtemp(prefix='safe-'),
           PQSB_LEVEL='64', PQSB_WATCH_WALLET='watch-ui-safe', PQSB_SLIPSTREAM_URL=slip.url)
proc = subprocess.Popen([sys.executable, '-m', 'pqwallet.server', '--port', str(port), '--test-limits'], cwd=APP, env=env,
                        stdout=subprocess.DEVNULL, stderr=open('/tmp/ristretto-safe.log', 'w'))
url = f'http://127.0.0.1:{port}/'
errors = []
try:
    import urllib.request
    for _ in range(80):
        try:
            urllib.request.urlopen(url + 'api/status', timeout=2)
            break
        except Exception:
            time.sleep(0.25)
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'])
        ctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, permissions=['camera'])
        pg = ctx.new_page()
        pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.on('console', lambda m: m.type == 'error' and '400 (Bad Request)' not in m.text and errors.append(m.text))
        pg.goto(url)
        shot = lambda name: pg.screenshot(path=os.path.join(a.shots, name + '.png'), full_page=True)

        pg.get_by_role('button', name='Créer un wallet', exact=True).click()
        pg.fill('input[name=p1]', PASS)
        pg.fill('input[name=p2]', PASS)
        pg.get_by_role('button', name='Continuer').click()
        expect(pg.locator('.words li')).to_have_count(24)
        words = [t.strip() for t in pg.locator('.words li').all_inner_texts()]
        pg.locator('#ok').check()
        pg.get_by_role('button', name='Vérifier ma copie').click()
        ins = pg.locator('form input')
        for k in range(ins.count()):
            ins.nth(k).fill(words[int(ins.nth(k).get_attribute('name')[1:])])
        pg.get_by_role('button', name='Créer le wallet').click()

        pg.locator('.nav').get_by_role('button', name='Recevoir').click()
        addr = pg.locator('#addr').inner_text().replace(' ', '').replace('\n', '')
        rt.pay(addr, 1_500_000)
        rt.mine(1)
        expect(pg.get_by_text('Reçu et protégé')).to_be_visible(timeout=30000)
        # ---- installable app and QR reader
        man = pg.request.get(url + 'manifest.webmanifest')
        assert man.headers['content-type'].startswith('application/manifest+json'), man.headers
        assert man.json()['short_name'] == 'Ristretto'
        assert pg.evaluate("navigator.serviceWorker.ready.then(r => !!r.active)")
        dest0 = rt.payer('getnewaddress', '', 'bech32')
        gif = pg.evaluate("t => { const q = qrcode(0, 'M'); q.addData(t); q.make(); return q.createDataURL(8, 4); }",
                          f'bitcoin:{dest0.upper()}?amount=0.0012&label=Caf%C3%A9')
        import base64
        qrfile = os.path.join(a.shots, 'qr.gif')
        open(qrfile, 'wb').write(base64.b64decode(gif.split(',', 1)[1]))
        pg.locator('.nav').get_by_role('button', name='Envoyer').click()
        pg.get_by_role('button', name='Scanner un QR code').click()
        expect(pg.get_by_role('heading', name='Scanner un QR code')).to_be_visible()
        shot('00-scanner')
        pg.locator('#snap').set_input_files(qrfile)
        expect(pg.locator('input[name=to]')).to_have_value(dest0, timeout=10000)
        expect(pg.locator('input[name=amount]')).to_have_value('0,00120000')
        shot('00-scan-rempli')
        pg.locator('.nav').get_by_role('button', name='Accueil').click()
        expect(pg.locator('.safecard')).to_be_visible()
        shot('01-accueil-carte-124')
        pg.locator('.safecard').click()
        expect(pg.get_by_role('heading', name='Pourquoi ce coffre')).to_be_visible()
        shot('02-coffre-124-vide')

        pg.get_by_role('button', name='Déposer').click()
        pg.fill('.sheet input[name=amount]', '0,006')
        pg.fill('.sheet input[name=fee]', '2')
        pg.get_by_role('button', name='Calculer le dépôt').click()
        expect(pg.get_by_role('heading', name='Vérifie le dépôt')).to_be_visible()
        shot('03-recap-depot')
        pg.fill('input[name=password]', PASS)
        pg.get_by_role('button', name='Signer et déposer').click()
        expect(pg.get_by_role('heading', name='Remis au mineur')).to_be_visible(timeout=120000)
        expect(pg.get_by_text('En attente d’un bloc du mineur')).to_be_visible()
        shot('04-depot-remis')
        assert len(slip.txs) == 1, slip.txs

        pg.get_by_role('button', name='Terminé').click()
        expect(pg.get_by_text('dépôt remis au mineur')).to_be_visible(timeout=15000)
        rt.call('generateblock', rt.addr, slip.txs[-1:])
        expect(pg.locator('.tag.ok', has_text='protégé')).to_be_visible(timeout=30000)
        shot('05-coffre-124-protege')

        dest = rt.payer('getnewaddress', '', 'bech32m')
        pg.get_by_role('button', name='Retirer').click()
        pg.fill('.sheet input[name=to]', dest)
        pg.fill('.sheet input[name=fee]', '2')
        pg.get_by_role('button', name='Calculer le retrait').click()
        expect(pg.get_by_role('heading', name='Vérifie le retrait')).to_be_visible()
        shot('06-recap-retrait')
        pg.fill('input[name=password]', PASS)
        pg.get_by_role('button', name='Signer et retirer').click()
        expect(pg.get_by_role('heading', name='Remis au mineur')).to_be_visible(timeout=300000)
        shot('07-retrait-remis')
        assert len(slip.txs) == 2
        rt.call('generateblock', rt.addr, slip.txs[-1:])
        pg.get_by_role('button', name='Terminé').click()
        expect(pg.locator('.tag', has_text='retiré')).to_be_visible(timeout=30000)
        pg.locator('[data-safe]').first.click()
        expect(pg.get_by_text('Script rejoué par le modèle d’Espresso')).to_be_visible()
        shot('08-preuves-retrait')
        pg.locator('.sheet [data-close]').click()
        pg.locator('.nav').get_by_role('button', name='Accueil').click()
        expect(pg.get_by_text('Déposé au coffre 124 bits')).to_be_visible(timeout=15000)
        expect(pg.get_by_text('Retiré du coffre 124 bits')).to_be_visible()
        shot('09-historique')
        got = sats(rt.payer('getreceivedbyaddress', dest, 1))
        assert got > 590_000, got
        b.close()
    print('ok', 'errors:', errors)
    sys.exit(1 if errors else 0)
finally:
    proc.terminate()
    slip.srv.shutdown()
    rt.stop()
