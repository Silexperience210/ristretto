"""Submission of nonstandard transactions to a miner: MARA's Slipstream service.

The high-security vault (the legacy lock, about 10 kB of bare script) is paid and spent by transactions that Bitcoin
Core's default relay rules refuse; they reach a block only through a miner that takes them directly. Slipstream is
MARA Pool's public, free service for that: POST /api/transactions with {"tx_hex": ...}. Espresso's own mainnet
Legacy spend went this way.

PQSB_SLIPSTREAM_URL replaces the address (the tests run a local stand-in). On regtest and other test networks without
it, the node itself takes the transaction (bitcoind -acceptnonstdtxn=1).
"""
import json
import os
import urllib.error
import urllib.request

DEFAULT_URL = 'https://slipstream.mara.com'
UA = 'Ristretto (PQSB wallet)'


class SubmitError(Exception):
    pass


def url():
    return os.environ.get('PQSB_SLIPSTREAM_URL', DEFAULT_URL).rstrip('/')


def configured():
    return 'PQSB_SLIPSTREAM_URL' in os.environ


def _request(method, path, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url() + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json',
                                          'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(65536)
            code = r.status
    except urllib.error.HTTPError as e:
        raw = e.read(65536) if hasattr(e, 'read') else b''
        raise SubmitError(f'Slipstream a refusé ({e.code}) : {_message(raw) or e.reason}')
    except (urllib.error.URLError, OSError) as e:
        raise SubmitError(f'Slipstream injoignable : {getattr(e, "reason", e)}')
    try:
        payload = json.loads(raw or b'null')
    except ValueError:
        payload = raw.decode('utf-8', 'replace')[:500]
    return code, payload


def _message(raw):
    try:
        d = json.loads(raw)
    except ValueError:
        return raw.decode('utf-8', 'replace')[:300].strip()
    if isinstance(d, dict):
        for k in ('message', 'error', 'detail', 'reason', 'status'):
            if d.get(k):
                return str(d[k])[:300]
    return json.dumps(d)[:300]


def submit(tx_hex):
    """Hands one transaction to the miner. Returns the service's answer (kept as the receipt)."""
    code, payload = _request('POST', '/api/transactions', {'tx_hex': tx_hex})
    return {'code': code, 'answer': payload}


def rates():
    """The service's current rates, as it gives them (None when it cannot be reached)."""
    try:
        return _request('GET', '/api/rates', timeout=10)[1]
    except SubmitError:
        return None
