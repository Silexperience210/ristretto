"""The whole path through the page in a real browser (Chromium, phone size): create a wallet and check the words,
receive, wait for the confirmation, send with change, follow the signing, open the vault's proofs, settings, reveal the
words. Screenshots of each screen go to --shots. Needs a running server and dev_node.py (its info file)."""
import argparse
import json
import os
import time

from playwright.sync_api import sync_playwright, expect

ap = argparse.ArgumentParser()
ap.add_argument('--url', default='http://127.0.0.1:3210/')
ap.add_argument('--info', default='/tmp/pqsb-dev-node.json')
ap.add_argument('--shots', default='/tmp/pqsb-shots')
ap.add_argument('--password', default='correct-horse-9')
a = ap.parse_args()
os.makedirs(a.shots, exist_ok=True)
info = json.load(open(a.info))


def node(cmd):
    with open(a.info + '.cmd', 'a') as f:
        f.write(cmd + '\n')
    while os.path.exists(a.info + '.cmd'):
        time.sleep(0.2)


errors = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={'width': 390, 'height': 844}, device_scale_factor=2)
    pg.on('pageerror', lambda e: errors.append(str(e)))
    # the 400 answers to the wrong password and the wrong word are expected: the test asks for them
    pg.on('console', lambda m: m.type == 'error' and '400 (Bad Request)' not in m.text and errors.append(m.text))
    shot = lambda name: pg.screenshot(path=os.path.join(a.shots, name + '.png'), full_page=True)

    pg.goto(a.url)
    expect(pg.get_by_role('button', name='Créer un wallet', exact=True)).to_be_visible()
    shot('01-bienvenue')
    pg.get_by_role('button', name='Créer un wallet', exact=True).click()
    pg.fill('input[name=p1]', a.password)
    pg.fill('input[name=p2]', 'different-pass')
    pg.get_by_role('button', name='Continuer').click()
    expect(pg.locator('#err')).to_contain_text('différents')
    pg.fill('input[name=p2]', a.password)
    pg.get_by_role('button', name='Continuer').click()
    expect(pg.locator('.words li')).to_have_count(24)
    words = [t.strip() for t in pg.locator('.words li').all_inner_texts()]
    shot('02-mots')
    pg.locator('#ok').check()
    pg.get_by_role('button', name='Vérifier ma copie').click()
    inputs = pg.locator('form input')
    n = inputs.count()
    # a wrong word first
    first = inputs.nth(0)
    first.fill('abandon' if words[int(first.get_attribute('name')[1:])] != 'abandon' else 'zoo')
    for k in range(1, n):
        el = inputs.nth(k)
        el.fill(words[int(el.get_attribute('name')[1:])])
    pg.get_by_role('button', name='Créer le wallet').click()
    expect(pg.locator('#err')).to_contain_text('ne correspond pas')
    first.fill(words[int(first.get_attribute('name')[1:])])
    shot('03-verification')
    pg.get_by_role('button', name='Créer le wallet').click()
    expect(pg.get_by_text('Aucun coffre approvisionné')).to_be_visible(timeout=60000)
    shot('04-accueil-vide')

    pg.locator('.nav').get_by_role('button', name='Recevoir').click()
    expect(pg.locator('.qr svg')).to_be_visible()
    addr = pg.locator('#addr').inner_text().replace(' ', '').replace('\n', '')
    shot('05-recevoir')
    node(f'pay {addr} 2500000')
    expect(pg.get_by_text('Paiement détecté')).to_be_visible(timeout=30000)
    shot('06-paiement-detecte')
    node('mine 1')
    expect(pg.get_by_text('Reçu et protégé')).to_be_visible(timeout=30000)

    pg.locator('.nav').get_by_role('button', name='Accueil').click()
    expect(pg.get_by_text('1 coffre protégé')).to_be_visible(timeout=30000)
    shot('07-accueil-protege')

    # the fee estimates arrive late (a slow node): what was typed must stay
    release = []
    pg.route('**/api/fees', lambda route: release.append(route))
    pg.evaluate('S.fees = null')
    pg.locator('.nav').get_by_role('button', name='Envoyer').click()
    pg.fill('input[name=to]', info['payer_address'])
    wait_until = time.time() + 10
    while not release and time.time() < wait_until:
        pg.wait_for_timeout(100)
    assert release, 'the fee request was not intercepted: the scenario did not run'
    for r in release:
        r.continue_()
    pg.unroute('**/api/fees')
    pg.wait_for_timeout(800)
    assert pg.input_value('input[name=to]') == info['payer_address'], 'the address was wiped by the fee estimates'
    pg.fill('input[name=amount]', '0,004')
    pg.get_by_role('button', name='Rapide').click()
    pg.fill('input[name=custom]', '4,5')
    shot('08-envoyer')
    pg.get_by_role('button', name='Vérifier l’envoi').click()
    expect(pg.get_by_text('Vérifie avant de signer')).to_be_visible()
    expect(pg.get_by_text('4,5 sat/vB')).to_be_visible()
    shot('09-recapitulatif')
    pg.fill('input[name=password]', 'wrong-password')
    pg.get_by_role('button', name='Signer et envoyer').click()
    expect(pg.locator('#err')).to_contain_text('mot de passe incorrect', timeout=10000)
    pg.fill('input[name=password]', a.password)
    pg.get_by_role('button', name='Signer et envoyer').click()
    expect(pg.get_by_text('Recherche de la signature')).to_be_visible(timeout=15000)
    time.sleep(1.5)
    shot('10-signature')
    expect(pg.get_by_role('heading', name='Envoyé')).to_be_visible(timeout=900000)
    shot('11-envoye')
    node('mine 1')
    pg.get_by_role('button', name='Terminé').click()
    expect(pg.locator('.item').filter(has_text='Envoyé à').filter(has_text='1 confirmation')).to_be_visible(timeout=30000)
    fee_txt = pg.locator('.item').filter(has_text='Envoyé à').inner_text()
    time.sleep(4)
    shot('12-accueil-apres-envoi')

    pg.locator('.nav').get_by_role('button', name='Coffres').click()
    expect(pg.locator('.tag', has_text='dépensé')).to_be_visible(timeout=20000)
    shot('13-coffres')
    pg.locator('.item').filter(has_text='dépensé').first.click()
    expect(pg.get_by_role('heading', name='Preuves')).to_be_visible()
    shot('14-preuves')

    pg.get_by_role('button', name='Réglages').click()
    pg.get_by_role('button', name='Afficher mes 24 mots').click()
    pg.fill('.sheet input[name=password]', a.password)
    pg.locator('.sheet').get_by_role('button', name='Afficher').click()
    expect(pg.locator('.sheet .words li')).to_have_count(24)
    assert [t.strip() for t in pg.locator('.sheet .words li').all_inner_texts()] == words
    shot('15-reglages-mots')
    b.close()

print(json.dumps({'ok': not errors, 'errors': errors, 'words': len(words), 'send_item': fee_txt}, ensure_ascii=False))
