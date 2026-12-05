"""python3 -m perito_dashboard --data-dir data --site-dir site"""
import argparse
import re
import sys
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from . import refresh_and_build
from ._refresh import _SourceFailure


_OUTCOMES = {'national': {'updated', 'unchanged', 'failed'}, 'uf': {'updated', 'unchanged', 'failed', 'blocked'}}
_KIND = re.compile(r'http_[0-9]{3}|timeout|refused|reset|dns|tls|network|invalid')


def _write_github_output(path, report, published):
    """Append fixed-vocabulary lines only; unknown values degrade to empty."""
    outcomes, kinds = report.get('outcomes') or {}, report.get('kinds') or {}
    publication = outcomes.get('publication') if published else None
    lines = [f"{feed}={outcomes[feed] if outcomes.get(feed) in allowed else ''}" for feed, allowed in _OUTCOMES.items()]
    lines.append(f"publication={publication if publication in ('complete', 'partial') else 'none'}")
    lines += [f"{feed}_kind={kinds[feed] if _KIND.fullmatch(kinds.get(feed, '')) else ''}" for feed in _OUTCOMES]
    with open(path, 'a', encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\n')


def main():
    parser = argparse.ArgumentParser(description="Refresh official PF/PCF aggregates and build a static site.")
    parser.add_argument("--data-dir", default="data", help="Dedicated persisted aggregate directory (default: data)")
    parser.add_argument("--site-dir", default="site", help="Dedicated generated artifact directory (default: site)")
    parser.add_argument("--github-output", default=None, metavar="PATH",
                        help="Append per-feed outcomes and failure kinds to this GitHub Actions output file")
    args = parser.parse_args()
    report, published = {}, False
    try:
        result = refresh_and_build(args.data_dir, args.site_dir, report=report)
        published = True
    except (ValueError, OSError, BadZipFile, ParseError, KeyError) as exc:
        message = exc.operator_message if isinstance(exc, _SourceFailure) else str(exc)
        print(f"Refresh/build failed; no candidate published: {message}", file=sys.stderr)
        return 1
    finally:
        if args.github_output:
            _write_github_output(args.github_output, report, published)
    summary = '; '.join(f'{key}={value}' for key, value in result.items())
    print(f"Refresh/build succeeded ({summary}): aggregates in {args.data_dir}; static artifact in {args.site_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
