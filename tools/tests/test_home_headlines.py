"""Offline checks for the daily homepage update and the no-report publish path."""
import json
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import auto_refresh as ar
import home_headlines as hh

NOW = datetime(2026, 12, 23, 15, tzinfo=UTC)


def market(**edits):
    return dict({'title': 'Markets open higher', 'published_utc': '2026-12-23T14:30:00Z',
                 'score': 5, 'link': 'https://www.cnbc.com/markets/article.html'}, **edits)


def brief(*items):
    return json.dumps({'news': {'headlines': items}}).encode()


def rss(title='A new champion wins the final table', slug='final-table', day=22):
    return (f'<rss><channel><item><title>{title}</title>'
            f'<link>https://www.pokernews.com/news/2026/12/{slug}.htm</link>'
            f'<pubDate>Tue, {day} Dec 2026 10:30:00 GMT</pubDate></item></channel></rss>').encode()


class Headlines(unittest.TestCase):
    def test_freshest_day_then_score(self):
        feed = brief(None, market(score=100, published_utc='2026-12-23T01:00:00Z'),
                     market(score=1), market(title='Latest &amp; strongest', score=6))
        self.assertEqual(hh.select('markets', feed, NOW)['title'], 'Latest & strongest')

    def test_google_news_article_from_morning_line(self):
        url = 'https://news.google.com/rss/articles/CBMi_12-A?oc=5'
        title = 'Markets - ' + 'x' * 115
        item = market(title=title + ' - Yahoo! Finance Canada', link=url)
        expected = dict(title=title, source='Yahoo! Finance Canada', url=url, date='2026-12-23')
        self.assertEqual(hh.select('markets', brief(item), NOW), expected)
        for edits in ({'title': 'Missing publisher'}, {'title': 'Markets - Sponsored'},
                      {'title': 'Markets - Poker News'}, {'title': 'X' + item['title']},
                      {'link': url.replace('google.com', 'google.com.evil')},
                      {'link': url.replace('/rss/articles/', '/redirect/')},
                      {'link': url.replace('CBMi_12-A', '')}):
            self.assertIsNone(hh.select('markets', brief({**item, **edits}), NOW), edits)

    def test_wrong_source_promo_future_and_expired(self):
        feed = brief(market(link='https://cnbc.com@other.net/story'), market(link='http://cnbc.com/a'),
                     market(title='Sponsored story'), market(published_utc='2026-12-23T16:00:00Z'),
                     market(published_utc='2026-12-19T12:00:00Z'), market(published_utc='invalid'))
        self.assertIsNone(hh.select('markets', feed, NOW))
        for data in (rss('Win a seat'), rss('PokerStars champion'), rss(slug='betmgm-title'),
                     rss(day=16), rss().replace(b'www.pokernews.com', b'www.pokernews.com.evil')):
            self.assertIsNone(hh.select('gambling', data, NOW))
        with self.assertRaises(ValueError):
            hh.select('gambling', b'<!DOCTYPE rss>' + rss(), NOW)

    def test_failure_isolated_dry_run_and_no_rewrite(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / 'stories.json'
            file.write_text('{}')
            with patch.object(hh, 'fetch', side_effect=[TimeoutError(), rss()] * 2):
                self.assertTrue(hh.update(file, NOW, dry_run=True))
                self.assertEqual(file.read_text(), '{}')
                self.assertTrue(hh.update(file, NOW))
            old = json.loads(file.read_text())
            self.assertEqual(old['gambling']['date'], '2026-12-22')
            with patch.object(hh, 'fetch', side_effect=[brief(market()), b'<broken>']):
                self.assertTrue(hh.update(file, NOW))
            updated = json.loads(file.read_text())
            self.assertEqual(old['gambling'], updated['gambling'])
            self.assertEqual(updated['markets']['source'], 'CNBC')
            with patch.object(hh, 'fetch', side_effect=[brief(market(title='Same day')), rss(day=21)]):
                self.assertFalse(hh.update(file, NOW))

    def test_no_reports_still_runs_checks_before_publish(self):
        ok = subprocess.CompletedProcess([], 0, 'ok  checks', '')
        with tempfile.TemporaryDirectory() as root, patch.object(ar, 'git', side_effect=['', 'data/home_headlines.json', '']) as git, \
                patch.object(ar, 'run', return_value=ok) as run, patch.object(ar, 'publish', return_value='live') as publish:
            ar.finish(root, root, 'day', 'daily', [], [], [], headlines=True)
            self.assertEqual(git.call_args.args[-1], 'data/home_headlines.json')
            self.assertIn('tools/home_headlines.py', run.call_args_list[0].args[0])
            self.assertIn('tools/run_checks.py', run.call_args_list[1].args[0])
            publish.assert_called_once_with(root, True)

    def test_no_unrelated_publish(self):
        with tempfile.TemporaryDirectory() as root, patch.object(ar, 'git', return_value='reports/x.html'), \
                patch.object(ar, 'run') as run:
            ar.finish(root, root, 'day', 'daily', [], [], [], headlines=True)
            ar.finish(root, root, 'day', 'weekly', [], [], [])
            run.assert_not_called()
