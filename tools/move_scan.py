"""Price-move scan: the stock reports whose price has moved a lot since their banner date with no results due, each a
T1 refresh (Oki, 11 Dec 2026).   Run: py -3 tools/move_scan.py [--write FILE]

Rule. move = latest settled Yahoo close / the report's header price - 1. A report triggers when |move| reaches
  IMPORTANT_PCT (10%) for an important company: a Nasdaq-100 or Dow member, or one of the TOP_SP500 (50) largest
  S&P 500 members by the header market cap in US dollars (manifest market_cap_usd), or
  OTHER_PCT (20%) for every other report.
A report with results in the refresh queue window (any queue item: overdue, due, waiting or upcoming) is left to its
earnings refresh. The refresh resets the banner, so a report triggers again only on a fresh move from its new price.
News that does not move the price (8-K filings) is not a trigger yet: SEC asks automated clients for a contact
address, which is still to be decided (Oki, 11 Dec 2026).

The 06:30 daily run (auto_refresh.py, T1) scans and adds these reports to its work; --write saves the list in the
--moves file format for a manual run. Reads the manifest and Yahoo daily closes; no AI, no writes to reports."""
import argparse
import datetime
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, TypedDict

import repodata as rd
import refresh_queue as rq

IMPORTANT_PCT = 10.0
OTHER_PCT = 20.0
TOP_SP500 = 50
SPLIT_HINT_PCT = 50.0
WORKERS = 4

Date = datetime.date


class Move(TypedDict):
    slug: str
    move_pct: float
    price_date: str
    important: bool
    why: str


def important_slugs(records: dict[str, rd.ReportRecord]) -> set[str]:
    """Nasdaq-100 and Dow members, plus the TOP_SP500 largest S&P 500 members by header market cap (US dollars)."""
    out = {s for s, r in records.items() if r.get('ndx') or r.get('dow30_added')}
    sp = sorted((s for s, r in records.items() if r.get('sp500_added') and isinstance(r.get('market_cap_usd'), (int, float))),
                key=lambda s: -records[s]['market_cap_usd'])
    return out | set(sp[:TOP_SP500])


def candidates(records: dict[str, rd.ReportRecord], queued: set[str]) -> list[str]:
    """Live stock reports with a header price and no results in the queue window."""
    gone = set(rd.ARCHIVED) | set(rd.RENAMED) | set(rd.LEFT_INDEX) | set(getattr(rd, 'GONE_CARDS', {}))
    return sorted(s for s, r in records.items()
                  if s not in gone and s not in queued and isinstance(r.get('price'), (int, float)) and r.get('as_of'))


def scan(records: dict[str, rd.ReportRecord], queued: set[str], closes: Callable[[str, str], dict[Date, float]],
         workers: int = WORKERS) -> tuple[list[Move], list[str]]:
    """(the reports that moved past their bar, largest move first; the reports whose closes could not be read)."""
    imp = important_slugs(records)
    slugs = candidates(records, queued)

    def one(slug: str) -> Move | str | None:
        r = records[slug]
        try:
            c = closes(slug, r['ticker'])
        except Exception as e:   # noqa: BLE001 - one failed fetch must not stop the scan; it is reported
            return f'{slug}: {type(e).__name__}: {str(e)[:80]}'
        after = sorted(d for d in c if d.isoformat() > r['as_of'])
        if not after:
            return None
        last = after[-1]
        pct = (c[last] / r['price'] - 1) * 100
        bar = IMPORTANT_PCT if slug in imp else OTHER_PCT
        if abs(pct) < bar:
            return None
        # Yahoo's closes are split-adjusted and the banner price is not: a split reads as a huge move. The report
        # still needs the refresh (its header price is wrong), so it stays listed with a note (SNDK, Keyence, 11 Dec)
        split = ' (over 50%: check for a stock split before reading it as a move)' if abs(pct) > SPLIT_HINT_PCT else ''
        return {'slug': slug, 'move_pct': round(pct, 1), 'price_date': last.isoformat(), 'important': slug in imp,
                'why': f"{'important' if slug in imp else 'other'} ({bar:.0f}% bar): {r['price']} on {r['as_of']} "
                       f"-> {c[last]:.2f} on {last.isoformat()}{split}"}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(one, slugs))
    moves = sorted((m for m in res if isinstance(m, dict)), key=lambda m: -abs(m['move_pct']))
    return moves, [e for e in res if isinstance(e, str)]


def queued_slugs(qdir: str) -> set[str]:
    """Reports with results in the refresh queue window (queue.json, written by refresh_queue.py)."""
    with open(os.path.join(qdir, 'queue.json'), encoding='utf-8') as fh:
        queue = json.load(fh)
        pending = queue.get('recovery', {}).get('pending', [])
        return {i['slug'] for i in queue['items'] + pending}


def write(path: str, moves: list[Move], failures: list[str]) -> None:
    """The --moves file format of auto_refresh.py, with the rule and the failed fetches."""
    rd.write_json(path, {
        'reason': f'Price-move T1 (Oki, 11 Dec 2026): {IMPORTANT_PCT:.0f}%+ since the banner for an important company '
                  f'(Nasdaq-100, Dow, top {TOP_SP500} S&P 500 by market cap), {OTHER_PCT:.0f}%+ for the rest; '
                  'no results in the queue window; Yahoo daily closes',
        'generated_at': datetime.datetime.now().isoformat(timespec='minutes'),
        'failures': failures, 'items': moves}, indent=1)


def main(argv: list[str] | None = None) -> int:
    ap = rd.parser('Price-move scan: reports that moved past their bar since the banner, no results due.')
    ap.add_argument('--write', help='save the list here in the --moves file format')
    args: argparse.Namespace = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding='utf-8')   # type: ignore[union-attr]
    records = rd.load_report_records(args.repo)
    moves, failures = scan(records, queued_slugs(os.path.join(args.repo, 'tasks', 'queue')), rq.daily_closes)
    for m in moves:
        print(f"{m['slug']:10} {m['move_pct']:+6.1f}%  {m['why']}")
    print(f'moves: {len(moves)} ({sum(m["important"] for m in moves)} important)'
          + (f' · FETCH FAILURES {len(failures)}: ' + '; '.join(failures[:5]) if failures else ''))
    if args.write:
        write(args.write, moves, failures)
    return 0


if __name__ == '__main__':
    sys.exit(main())
