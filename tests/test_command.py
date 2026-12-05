"""The CLI wraps the same full refresh/build operation used by acceptance tests."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from functools import partial
from unittest.mock import patch

from perito_dashboard import refresh_and_build
from tests.sources import ARCHIVE_URL, CHECK_TIME, ControlledArchive, UnavailableUF


class CommandTests(unittest.TestCase):
    def test_module_command_exposes_dedicated_data_and_site_directories(self):
        result = subprocess.run([sys.executable, "-m", "perito_dashboard", "--help"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--data-dir", result.stdout)
        self.assertIn("--site-dir", result.stdout)

    def test_cli_partial_success_publishes_national_when_browser_transport_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            program = r'''
import io, runpy, sys
from unittest.mock import patch
from tests.sources import ControlledArchive, ARCHIVE_URL
source = ControlledArchive()
def response(url, **kwargs):
    if url == ARCHIVE_URL:
        return io.BytesIO(source.archive_index().encode())
    if url == ARCHIVE_URL + '2026/':
        return io.BytesIO(source.year_index('2026').encode())
    return io.BytesIO(source.spreadsheet(url))
sys.argv = ['perito_dashboard', '--data-dir', sys.argv[1], '--site-dir', sys.argv[2]]
with patch('urllib.request.urlopen', side_effect=response), patch('subprocess.Popen', side_effect=OSError('controlled UF runtime unavailable')):
    runpy.run_module('perito_dashboard', run_name='__main__')
'''
            result = subprocess.run([sys.executable, '-c', program, str(root / 'data'), str(root / 'site')],
                                    capture_output=True, text=True, timeout=15,
                                    env={**os.environ, 'PERITO_RETRY_DELAYS': '0,0,0', 'PERITO_RUNTIME_ROOT': '', 'PERITO_NODE': sys.executable,
                                         'PERITO_CHROME': sys.executable})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('publication=partial', result.stdout)
            self.assertIn('national=updated', result.stdout)
            self.assertIn('uf: runtime_setup; check ', result.stderr)
            self.assertNotIn('controlled UF runtime unavailable', result.stderr)
            self.assertTrue((root / 'site/data/history.json').exists())
            self.assertFalse((root / 'data/uf.json').exists())

    def test_failed_collection_reports_nonzero_exit_and_preserves_accepted_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data, site = root / "data", root / "site"
            refresh_and_build(data, site, source=ControlledArchive(), uf_source=UnavailableUF(), clock=lambda: CHECK_TIME)
            before = {path.relative_to(root): path.read_bytes()
                      for path in root.rglob("*") if path.is_file()}
            # run_module uses the same entrypoint as `python -m`; only HTTP is
            # controlled, before the application imports its network dependency.
            program = """
import runpy
import sys
from unittest.mock import patch
sys.argv = ['perito_dashboard', '--data-dir', sys.argv[1], '--site-dir', sys.argv[2]]
with patch('urllib.request.urlopen', side_effect=TimeoutError('controlled archive outage cookie=SECRET')), \\
     patch('subprocess.Popen', side_effect=OSError('controlled UF runtime unavailable DevTools=SECRET')):
    runpy.run_module('perito_dashboard', run_name='__main__')
"""
            result = subprocess.run([sys.executable, "-c", program, str(data), str(site)],
                                    capture_output=True, text=True,
                                    env={**os.environ, 'PERITO_RETRY_DELAYS': '0,0,0', 'PERITO_RUNTIME_ROOT': '', 'PERITO_NODE': sys.executable,
                                         'PERITO_CHROME': sys.executable})
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("Refresh/build failed; no candidate published:", result.stderr)
            self.assertIn('national: source_unavailable_or_invalid (kind=timeout); check ', result.stderr)
            self.assertIn('uf: runtime_setup; check ', result.stderr)
            self.assertNotIn(ARCHIVE_URL, result.stderr)
            self.assertNotIn('controlled archive outage', result.stderr)
            self.assertNotIn('controlled UF runtime unavailable', result.stderr)
            self.assertNotIn('SECRET', result.stderr)
            self.assertLess(len(result.stderr), 700)
            after = {path.relative_to(root): path.read_bytes()
                     for path in root.rglob("*") if path.is_file()}
            self.assertEqual(after, before)

    def test_github_output_written_even_when_all_feeds_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / 'out.txt'
            out.write_text('earlier=kept\n')
            program = """
import runpy
import sys
from unittest.mock import patch
sys.argv = ['perito_dashboard', '--data-dir', sys.argv[1], '--site-dir', sys.argv[2], '--github-output', sys.argv[3]]
with patch('urllib.request.urlopen', side_effect=TimeoutError('controlled archive outage cookie=SECRET')), \\
     patch('subprocess.Popen', side_effect=OSError('controlled UF runtime unavailable DevTools=SECRET')):
    runpy.run_module('perito_dashboard', run_name='__main__')
"""
            result = subprocess.run([sys.executable, "-c", program, str(root / 'data'), str(root / 'site'), str(out)],
                                    capture_output=True, text=True, timeout=30,
                                    env={**os.environ, 'PERITO_RETRY_DELAYS': '0,0,0', 'PERITO_RUNTIME_ROOT': '',
                                         'PERITO_NODE': sys.executable, 'PERITO_CHROME': sys.executable})
            self.assertEqual(result.returncode, 1, result.stderr)
            lines = out.read_text().splitlines()
            self.assertEqual(lines[0], 'earlier=kept')
            for line in ('national=failed', 'national_kind=timeout', 'uf=failed', 'publication=none'):
                self.assertIn(line, lines)
            # UFRuntimeError (runtime setup, from OSError) is a closed UF type: kind is invalid.
            self.assertEqual([l for l in lines if l.startswith('uf_kind=')], ['uf_kind=invalid'])
            text = out.read_text()
            self.assertNotIn(ARCHIVE_URL, text)
            self.assertNotIn('SECRET', text)

    def test_github_output_reports_partial_success_kinds(self):
        from perito_dashboard import __main__ as cli
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / 'out.txt'
            wrapped = partial(refresh_and_build, source=ControlledArchive(), uf_source=UnavailableUF(),
                              clock=lambda: CHECK_TIME)
            argv = ['perito_dashboard', '--data-dir', str(root / 'data'), '--site-dir', str(root / 'site'),
                    '--github-output', str(out)]
            with patch.object(sys, 'argv', argv), patch.object(cli, 'refresh_and_build', wrapped):
                self.assertEqual(cli.main(), 0)
            lines = out.read_text().splitlines()
            for line in ('national=updated', 'uf=failed', 'publication=partial', 'national_kind=', 'uf_kind=invalid'):
                self.assertIn(line, lines)

    def test_github_output_reports_none_for_non_source_failure(self):
        from perito_dashboard import __main__ as cli
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / 'out.txt'
            argv = ['perito_dashboard', '--data-dir', str(root), '--site-dir', str(root / 'site'),
                    '--github-output', str(out)]
            with patch.object(sys, 'argv', argv):
                self.assertEqual(cli.main(), 1)
            lines = out.read_text().splitlines()
            for line in ('national=', 'uf=', 'publication=none', 'national_kind=', 'uf_kind='):
                self.assertIn(line, lines)


if __name__ == "__main__":
    unittest.main()
