"""Update the two dated homepage links. Run python tools/home_headlines.py --dry-run to preview.
The daily T1 job handles checks and publishing. A manual run writes only data/home_headlines.json.
"""
import argparse
import html
import json
import math
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import reportlib

FILE = Path(__file__).resolve().parents[1] / 'data' / 'home_headlines.json'
FEEDS = {'markets': 'https://jonoki.github.io/ttg-brief/brief.json', 'gambling': 'https://www.pokernews.com/rss.php'}
OUTLETS = {'cnbc.com': 'CNBC', 'reuters.com': 'Reuters', 'marketwatch.com': 'MarketWatch',
           'finance.yahoo.com': 'Yahoo Finance', 'wsj.com': 'WSJ', 'ft.com': 'Financial Times',
           'bloomberg.com': 'Bloomberg'}
# Match the homepage's date boundaries and expiry windows.
DAYS = {'markets': 4, 'gambling': 7}
LIMIT = 2_000_000
# Public links are editorial only. Check slugs too, even if a sponsor is absent from the headline.
EXCLUDE = re.compile(
    r'promo|sponsor|affiliate|sign.up|free.bet|bonus|deposit|freeroll|satellite|guaranteed|jackpot|'
    r'best.sites|betting.odds|play.now|win.a.seat|sportsbook|casino|online.poker|'
    r'bet365|betway|bet.?mgm|draft.?kings|fan.?duel|poker.?stars|gg.?poker|party.?poker|'
    r'888|bet.?rivers|betfair|unibet|bovada|bodog|caesars|wynn|venetian|borgata|hard.rock|'
    r'grosvenor|winamax|poker.?go|wpt.?global|club.?wpt|poker.?bros|hustler|poker.?baazi|'
    r'coin.?poker|bally.s|\bacr\b|\bmgm\b|\bstake\b', re.I)
POKER_NEWS = re.compile(r'\b(wins?|winner|champion(ship)?|bracelet|final table|title|main event|'
                        r'player of the year|hall of fame|legislation|regulation|tax|fraud|cheating)\b', re.I)


def fetch(url: str) -> bytes:
    with urlopen(Request(url, headers={'User-Agent': 'TheTiltedGent/1.0'}), timeout=12) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError('oversized feed')
    return data


def rows(slot: str, data: bytes):
    if slot == 'markets':
        doc = json.loads(data)
        news = doc.get('news') if isinstance(doc, dict) else None
        items = news.get('headlines') if isinstance(news, dict) else None
        if not isinstance(items, list):
            raise ValueError('missing headlines')
        for item in items:
            if isinstance(item, dict):
                yield item.get('title'), item.get('link'), item.get('published_utc'), item.get('score', 0)
    else:
        if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper() or b'\0' in data:
            raise ValueError('unsafe XML')
        channel = ET.fromstring(data).find('channel')
        if channel is None:
            raise ValueError('missing RSS channel')
        for row in channel.findall('item'):
            yield row.findtext('title'), row.findtext('link'), row.findtext('pubDate'), 0


def select(slot: str, data: bytes, now: datetime) -> dict | None:
    eastern = ZoneInfo('America/New_York')
    today = now.astimezone(eastern).date()
    choices = []
    for title, link, stamp, score in rows(slot, data):
        if not all(isinstance(s, str) and s.strip() for s in (title, link, stamp)):
            continue
        title = ' '.join(html.unescape(title).split())
        link = link.strip()
        if not title or re.search(r'[\s\\<>\x00-\x1f]', link) or re.search(r'[<>]', title):
            continue
        if EXCLUDE.search(title + ' ' + unquote(link)):
            continue
        try:
            url = urlsplit(link)
            if url.scheme != 'https' or not url.path.strip('/'):
                continue
            if slot == 'markets':
                source = OUTLETS.get(url.netloc.removeprefix('www.'))
                # Morning Line also carries Google News RSS links. The feed appends the
                # publisher to the title, so measure the headline after splitting it.
                if url.netloc == 'news.google.com' and re.fullmatch(r'/rss/articles/[A-Za-z0-9_-]+={0,2}', url.path):
                    title, _, source = title.rpartition(' - ')
                    if not title or not 2 <= len(source) <= 30 or '-' in source:
                        continue
                if not source or re.search('gambling|gaming|betting|wager|poker', title + ' ' + source, re.I):
                    continue
                published = datetime.fromisoformat(stamp)
                score = float(score or 0)
            else:
                if url.netloc != 'www.pokernews.com' or not url.path.startswith('/news/') or not POKER_NEWS.search(title):
                    continue
                source = 'PokerNews'
                published = parsedate_to_datetime(stamp)
            if len(title) > 125 or not published.tzinfo or published > now or not math.isfinite(score):
                continue
            day = published.astimezone(eastern).date()
        except (ValueError, TypeError, OverflowError):
            continue
        if 0 <= (today - day).days < DAYS[slot]:
            story = dict(title=title, source=source, date=day.isoformat(), url=link)
            choices.append(((day, score, published), story))
    return max(choices, key=lambda pair: pair[0])[1] if choices else None


def update(path: Path, now: datetime, dry_run: bool = False) -> bool:
    saved = json.loads(path.read_text(encoding='utf-8'))
    changed = False
    for slot, url in FEEDS.items():
        try:
            story = select(slot, fetch(url), now)
        except (OSError, HTTPException, ValueError, LookupError, ET.ParseError) as exc:
            print(f'{slot}: feed unavailable ({type(exc).__name__}), kept previous link')
            continue
        old = saved.get(slot) or {}
        if not story or story['date'] <= old.get('date', '') or story['url'] == old.get('url'):
            print(f'{slot}: no newer eligible story')
            continue
        saved[slot] = story
        changed = True
        print(f"{slot}: {story['source']} {story['date']} {story['title']}")
    if changed and not dry_run:
        reportlib.write_text(str(path), json.dumps(saved, indent=2, ensure_ascii=False) + '\n')
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true')
    update(FILE, datetime.now(UTC), parser.parse_args().dry_run)
