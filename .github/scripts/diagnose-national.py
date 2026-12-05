"""Temporary diagnostic: classify national archive access from the runner.

Prints only fixed-vocabulary classifications, HTTP codes, timings and
local exception class names; never response bodies.
"""
from copy import deepcopy
from pathlib import Path
import socket
import ssl
import sys
import time
import traceback
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

sys.path.insert(0, '.')
from perito_dashboard import _refresh as r  # noqa: E402

URLS = [
    r.ARCHIVE_URL,
    r.ARCHIVE_URL + '2025/',
    r.ARCHIVE_URL + '2026/',
    r.ARCHIVE_URL + '2025/CargosVagosVacancias_202507.ods',
    r.ARCHIVE_URL + '2026/CargosVagosVacancias_202610.ods',
    'https://pep.paineis.gov.br/extensions/pep/index.html',
]


def classify(exc):
    if isinstance(exc, HTTPError):
        return f'http_{exc.code}'
    reason = getattr(exc, 'reason', exc)
    if isinstance(reason, ssl.SSLCertVerificationError):
        return f'tls_verify({reason.verify_message})'
    if isinstance(reason, ssl.SSLError):
        return f'tls_other({type(reason).__name__})'
    if isinstance(reason, socket.gaierror):
        return 'dns'
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return 'timeout'
    if isinstance(reason, ConnectionRefusedError):
        return 'refused'
    if isinstance(reason, ConnectionResetError):
        return 'reset'
    return f'other({type(reason).__name__})'


print('python', sys.version.split()[0], ssl.OPENSSL_VERSION)
print('verify paths', ssl.get_default_verify_paths())
for url in URLS:
    for attempt in (1, 2, 3):
        start = time.monotonic()
        try:
            with urlopen(url, timeout=30) as response:
                size = len(response.read())
            print(f'urllib {attempt} ok status={response.status} bytes={size} '
                  f'secs={time.monotonic() - start:.2f} {url}')
        except (HTTPError, URLError, OSError) as exc:
            print(f'urllib {attempt} FAIL {classify(exc)} '
                  f'secs={time.monotonic() - start:.2f} {url}')

print('--- full national candidate')
history, _ = r._saved_history(Path('data'))
start = time.monotonic()
try:
    candidate, _ = r._national_candidate(deepcopy(history), r._OfficialArchive(),
                                         '2026-12-05T00:00:00Z')
    print('candidate OK', [o['reference_month'] for o in candidate['observations']],
          'corrections', len(candidate.get('corrections', [])))
except Exception as exc:  # diagnostic only
    chain = []
    while exc is not None:
        chain.append(type(exc).__name__ + ':' + (classify(exc) if isinstance(exc, (URLError, OSError)) else '-'))
        exc = exc.__cause__
    print('candidate FAIL', ' <- '.join(chain))
    traceback.print_exc(limit=0)
print(f'candidate secs={time.monotonic() - start:.2f}')
