"""Temporary diagnostic: run the exact Pages refresh on a copy of data and
print a classified exception chain for each failed feed. No publication."""
import shutil
import socket
import ssl
import sys
import tempfile
import traceback
from pathlib import Path
from urllib.error import HTTPError, URLError

sys.path.insert(0, '.')
from perito_dashboard import _refresh as r  # noqa: E402


def classify(exc):
    if isinstance(exc, HTTPError):
        return f'http_{exc.code}'
    reason = getattr(exc, 'reason', exc)
    for kind, name in ((ssl.SSLCertVerificationError, 'tls_verify'), (ssl.SSLError, 'tls_other'),
                       (socket.gaierror, 'dns'), (TimeoutError, 'timeout'),
                       (ConnectionRefusedError, 'refused'), (ConnectionResetError, 'reset'),
                       (ConnectionAbortedError, 'aborted'), (OSError, 'oserror')):
        if isinstance(reason, kind):
            return name
    return '-'


original = r._source_diagnostic


def spy(feed, exc):
    chain, cur = [], exc
    while cur is not None:
        chain.append(f'{type(cur).__name__}[{classify(cur)}]')
        cur = cur.__cause__ or cur.__context__
    print(f'DIAG {feed} chain:', ' <- '.join(chain))
    print(f'DIAG {feed} message:', str(exc)[:400].replace('\n', ' '))
    traceback.print_exception(exc, limit=4)
    return original(feed, exc)


r._source_diagnostic = spy
work = Path(tempfile.mkdtemp())
shutil.copytree('data', work / 'data')
try:
    print('DIAG outcome', r.refresh_and_build(work / 'data', work / 'site'))
except Exception as exc:
    print('DIAG top-level', type(exc).__name__, str(exc)[:400])
