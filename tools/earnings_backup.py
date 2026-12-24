"""Secondary US earnings calendar. Cached schedules are leads, never proof of a release.
Uses the global calendar's rate limiter, robots rules and earnings-date parser.
"""
import datetime as dt
from pathlib import Path
import json
import time

import global_calendar as gc
import refresh_queue as rq
import repodata as rd

# Scan the least recently checked names during sustained outages, even without a Nasdaq file.
# Leave time for the global calendar and the first-session prices within the runner's 30 minutes.
MAX_PAGES = 120
BUDGET = 420


def evidence(repo):
    path = Path(repo) / 'data' / 'earnings_recovery.json'
    doc = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    def index(rows):
        return {(rq.norm(r['ticker']), dt.date.fromisoformat(r['day']).isoformat()): r for r in rows}
    return index(doc.get('releases', [])), index(doc.get('exclude', []))


def stock_dates(cache, lib, priority, today, outage, fetcher):
    path = Path(cache) / 'us-stockanalysis.json'
    pages = gc.read_cache(str(path)) or {}
    errors = []
    stamp = today.isoformat()
    targets = {}
    # Revisit scheduled names promptly even if no Nasdaq snapshot exists for that day.
    for key, entry in pages.items():
        if key in lib and any(d['status'] == 'confirmed' and lib[key]['as_of'] < d['day'] <= stamp
                              for d in entry.get('dates', [])):
            priority.add(key)
    for key, h in lib.items():
        if gc.home_suffix(h['ticker']):
            continue
        url = gc.sa_url(h['ticker'])
        if url and (key in priority or outage):
            targets[key] = url
    def order(key):
        return (key not in priority, pages.get(key, {}).get('checked', ''), key)
    started = time.monotonic()
    attempts = failures = 0
    for key in sorted(targets, key=order):
        url = targets[key]
        if pages.get(key, {}).get('checked') == stamp:
            continue
        if attempts >= MAX_PAGES or failures >= 3 or time.monotonic() - started >= BUDGET:
            errors.append('Stock Analysis: partial scan, remaining names deferred')
            break
        if not fetcher.allowed(url):
            errors.append(f'Stock Analysis: {key} unavailable under robots rules')
            if fetcher.problems:
                break
            continue
        attempts += 1
        try:
            page = fetcher.fetch(url)
            dates = gc.sa_dates(page)
            if not dates:
                raise ValueError('missing earnings date')
            entry = pages.setdefault(key, {})
            entry.update(checked=stamp, url=url, dates=dates)
            for row in dates:
                if row['status'] == 'reported' and row['day'] <= stamp:
                    entry['reported'] = row
            failures = 0
        except (*gc.NET_ERRORS, ValueError) as e:
            errors.append(f'Stock Analysis {key}: {e}')
            failures += 1
    if attempts:
        rd.write_json(str(path), pages)
    return pages, errors + fetcher.problems


def reconcile(prints, lib, today, cache, repo, gaps, ahead, fetcher=None):
    """Keep actuals, verify dated candidates and carry reported events until the page covers them."""
    verified, exclusions = evidence(repo)
    stamp = today.isoformat()
    pending, accepted, sources = {}, {}, {}
    future = []
    for p in prints:
        key = rq.norm(p['symbol'])
        event = key, p['day']
        if key not in lib or event in exclusions:
            continue
        if p['day'] <= lib[key]['as_of'] or p['eps'] is not None or event in verified:
            accepted[event] = p
        elif p['day'] >= stamp:
            if p['day'] in gaps:
                future.append(event)
            else:
                accepted[event] = p
        else:
            pending[event] = p
    for event, row in verified.items():
        key, day = event
        if key in lib and lib[key]['as_of'] < day < stamp:
            accepted[event] = {**accepted.get(event, blank(lib[key]['ticker'], day, row['timing'])), 'timing': row['timing']}
            sources[event] = row['source']
    priority = {k for k, d in pending} | {k for k, d in future}
    pages, errors = stock_dates(cache, lib, priority, today, bool(gaps), fetcher or gc.Fetcher())
    for key, entry in pages.items():
        if key not in lib or entry.get('url') != gc.sa_url(lib[key]['ticker']):
            continue
        row = entry.get('reported')
        if row and lib[key]['as_of'] < row['day'] < stamp:
            event = key, row['day']
            if event not in exclusions and event not in accepted:
                accepted[event] = blank(lib[key]['ticker'], row['day'], row['timing'])
                sources[event] = entry['url']
        for d in entry.get('dates', []):
            if d['status'] == 'confirmed' and lib[key]['as_of'] < d['day'] < stamp and (key, d['day']) not in exclusions:
                pending.setdefault((key, d['day']), blank(lib[key]['ticker'], d['day'], d['timing']))
        if entry.get('checked') == stamp:
            for d in entry.get('dates', []):
                event = key, d['day']
                if d['status'] == 'confirmed' and d['day'] in gaps and event not in exclusions and \
                        stamp <= d['day'] <= (today + dt.timedelta(days=ahead)).isoformat():
                    future.append(event)
    unresolved = [{'slug': lib[k]['slug'], 'ticker': lib[k]['ticker'], 'day': day}
                  for k, day in sorted(set(pending) - set(accepted))]
    scheduled = [{'ticker': lib[k]['ticker'], 'day': d} for k, d in sorted(set(future))]
    info = {'sources': {f'{k} {d}': src for (k, d), src in sources.items()}, 'pending': unresolved,
            'schedules': scheduled, 'checked_today': sum(r.get('checked') == stamp for r in pages.values()),
            'gaps': gaps}
    return list(accepted.values()), info, errors


def blank(ticker, day, timing):
    return dict(symbol=ticker, day=day, timing=timing, eps=None, eps_forecast=None, surprise_pct=None,
                fiscal_quarter='')
