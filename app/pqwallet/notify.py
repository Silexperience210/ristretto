"""Notifications to the phone: ntfy (ntfy.sh, or the ntfy app on Umbrel) and Telegram.

Events: a payment arrives, it is confirmed, a signature ends (or fails), a send is confirmed, a send waits too long
(it can be sped up), an exposure audit ends. Amounts can be left out: a ntfy topic on ntfy.sh can be read by anyone
who knows its name. Sending is best effort, in the background: a notification that fails never stops the wallet.
"""
import json
import os
import threading
import time
import urllib.parse
import urllib.request

EVENTS = ('receive', 'confirm', 'signing', 'sent', 'stuck', 'audit')
STUCK_BLOCKS = 6


def default_config():
    return {'ntfy_url': '', 'ntfy_token': '', 'telegram_token': '', 'telegram_chat': '', 'hide_amounts': False,
            'events': {e: True for e in EVENTS}}


def check_config(cfg, old=None):
    out = default_config()
    old = old or {}
    for k in ('ntfy_token', 'telegram_token'):          # '••••' from the page means: keep the one saved
        if cfg.get(k) == '••••':
            cfg = dict(cfg, **{k: old.get(k, '')})
    out.update({k: cfg[k] for k in out if k in cfg})
    for k in ('ntfy_url',):
        u = (out[k] or '').strip()
        if u:
            p = urllib.parse.urlparse(u)
            if p.scheme not in ('http', 'https') or not p.netloc or len(p.path.strip('/')) == 0:
                raise ValueError('adresse ntfy attendue sous la forme https://ntfy.sh/mon-sujet')
        out[k] = u
    out['telegram_token'] = (out['telegram_token'] or '').strip()
    out['telegram_chat'] = str(out['telegram_chat'] or '').strip()
    if bool(out['telegram_token']) != bool(out['telegram_chat']):
        raise ValueError('Telegram : il faut le jeton du bot et l’identifiant de la conversation')
    out['hide_amounts'] = bool(out['hide_amounts'])
    out['events'] = {e: bool((cfg.get('events') or {}).get(e, True)) for e in EVENTS}
    return out


def public_view(c):
    """The configuration as the page sees it: tokens are never sent back, only whether they are set."""
    if not c:
        return default_config()
    return {**c, 'ntfy_token': '••••' if c.get('ntfy_token') else '', 'telegram_token': '••••' if c.get('telegram_token') else ''}


def fmt(sats):
    return f'{sats / 1e8:.8f}'.replace('.', ',') + ' BTC'


class Notifier:
    def __init__(self, get_config):
        self.get_config = get_config
        self.last = []            # the latest results, for the settings screen

    def enabled(self):
        c = self.get_config()
        return bool(c and (c.get('ntfy_url') or c.get('telegram_token')))

    def send(self, event, title, text, amount=None, wait=False):
        c = self.get_config()
        if not c or not self.enabled() or not c['events'].get(event, True):
            return None
        if amount is not None and not c['hide_amounts']:
            text = f'{text} : {fmt(amount)}'
        t = threading.Thread(target=self._deliver, args=(c, event, title, text), daemon=True)
        t.start()
        if wait:
            t.join(20)
        return True

    def _deliver(self, c, event, title, text):
        results = []
        if c.get('ntfy_url'):
            results.append(('ntfy', self._post(c['ntfy_url'], text.encode(), {
                'Title': _header(title),
                'Tags': {'receive': 'inbox_tray', 'confirm': 'lock', 'signing': 'key', 'sent': 'outbox_tray',
                         'stuck': 'hourglass', 'audit': 'mag'}.get(event, 'bell'),
                'Priority': '4' if event in ('stuck',) else '3',
                **({'Authorization': f'Bearer {c["ntfy_token"]}'} if c.get('ntfy_token') else {})})))
        if c.get('telegram_token'):
            base = os.environ.get('PQSB_TELEGRAM_API', 'https://api.telegram.org')     # tests point it elsewhere
            url = f'{base.rstrip("/")}/bot{c["telegram_token"]}/sendMessage'
            results.append(('telegram', self._post(url, json.dumps({'chat_id': c['telegram_chat'],
                                                                    'text': f'{title}\n{text}'}).encode(),
                                                   {'Content-Type': 'application/json'})))
        self.last = ([{'at': int(time.time()), 'event': event, 'channel': ch, 'ok': ok, 'detail': d}
                      for ch, (ok, d) in results] + self.last)[:10]

    @staticmethod
    def _post(url, body, headers):
        try:
            req = urllib.request.Request(url, body, dict(headers, **{'User-Agent': 'ristretto'}), method='POST')
            with urllib.request.urlopen(req, timeout=10) as r:
                return True, f'HTTP {r.status}'
        except Exception as e:
            return False, str(e)[:200]


def _header(s):
    """HTTP headers are latin-1: ntfy reads a title in UTF-8 when it is encoded as RFC 2047."""
    try:
        s.encode('latin-1')
        return s
    except UnicodeEncodeError:
        import base64
        return '=?UTF-8?B?' + base64.b64encode(s.encode()).decode() + '?='


def events_after_sync(wallet):
    """New things since the last look, each told once. The first look after a wallet is made or restored only
    remembers what is there, silently."""
    st = wallet.state
    # first look, or a rescan still running: what is found is history, not news
    first = st.get('notified') is None or bool(wallet.restore_job and wallet.restore_job.get('state') == 'scanning')
    seen = set(st.get('notified') or [])
    out = []
    tip = (wallet.chain_info or {}).get('blocks') or 0
    spends = {v['spend']['txid'] for v in st['vaults'] if v.get('spend') and v['spend'].get('txid')}
    for v in st['vaults']:
        f = v.get('funding')
        if f and f['txid'] not in spends:            # our own change is not news
            k = f'recv:{f["txid"]}:{f["vout"]}'
            if k not in seen:
                seen.add(k)
                if f['confs'] == 0:
                    out.append(('receive', 'Paiement reçu', f'Coffre {v["i"]}, en attente de confirmation', f['amount']))
            k = f'conf:{f["txid"]}:{f["vout"]}'
            if f['confs'] >= 1 and k not in seen:
                seen.add(k)
                out.append(('confirm', 'Paiement confirmé et protégé', f'Coffre {v["i"]}', f['amount']))
        s = v.get('spend')
        if s and s.get('onchain'):
            k = f'sent:{s["txid"]}'
            if s.get('confs', 0) >= 1 and k not in seen:
                seen.add(k)
                to = sum(d['amount'] for d in s.get('to') or [])
                out.append(('sent', 'Envoi confirmé' if to else 'Accélération confirmée', f'Coffre {v["i"]}',
                            to or None))
            k = f'stuck:{s["txid"]}'
            first_seen = s.get('first_seen_height')
            if first_seen is None and s.get('confs', 0) == 0 and tip:
                s['first_seen_height'] = tip
            elif s.get('confs', 0) == 0 and tip and first_seen and tip - first_seen >= STUCK_BLOCKS and k not in seen:
                seen.add(k)
                out.append(('stuck', 'Envoi en attente', f'Pas confirmé depuis {tip - first_seen} blocs : '
                            'tu peux l’accélérer depuis l’historique', None))
    st['notified'] = sorted(seen)
    return [] if first else out
