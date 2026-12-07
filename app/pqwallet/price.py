"""The bitcoin price in euros, for display only: one public request every few minutes, which sends no address and no
transaction. PQSB_PRICE=off turns it off; PQSB_PRICE_URL names another source with the same answer
({"EUR": price, ...}, as https://mempool.space/api/v1/prices gives)."""
import json
import os
import threading
import time
import urllib.request

URL = os.environ.get('PQSB_PRICE_URL', 'https://mempool.space/api/v1/prices')
EVERY = 300


class Price:
    def __init__(self, url=URL, enabled=None):
        self.url = url
        self.enabled = (os.environ.get('PQSB_PRICE', 'on') != 'off') if enabled is None else enabled
        self.value, self.at, self.error = None, 0, None
        self._busy = threading.Lock()

    def get(self, currency='EUR'):
        if not self.enabled:
            return None
        if time.time() - self.at > EVERY and self._busy.acquire(blocking=False):
            threading.Thread(target=self._fetch, args=(currency,), daemon=True).start()
        return self.value

    def _fetch(self, currency):
        try:
            req = urllib.request.Request(self.url, headers={'User-Agent': 'ristretto'})
            with urllib.request.urlopen(req, timeout=10) as r:
                v = float(json.load(r)[currency])
            if v > 0:
                self.value, self.error = v, None
        except Exception as e:  # display only: the wallet works without it
            self.error = str(e)
        finally:
            self.at = time.time()
            self._busy.release()
