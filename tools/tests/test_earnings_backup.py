"""Reproduce a partial Nasdaq outage without making network requests."""
import datetime as dt
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import earnings_backup as eb
import global_calendar as gc
import refresh_queue as rq
import move_scan as ms

TODAY = dt.date(2026, 12, 24)
DAY = '2026-12-17'
GAPS = {DAY: 'cached'}
LIB = {'ACN': dict(ticker='ACN', slug='acn', as_of='2026-10-30', ndx=False, dow=False)}
REPORTED = 'The last earnings date was Thursday, December 17, 2026, before market open.'


def fake_get(text):
    return gc.Fetcher(lambda url: 'User-agent: *\nAllow: /' if url.endswith('robots.txt') else text, lambda s: None)


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = self.root / (DAY + '.json')
        self.cache.write_text(json.dumps({'_fetched': '2026-12-16', 'data': {'rows': [{'symbol': 'ACN'}]}}))

    def replay(self, text, prints=None):
        return eb.reconcile(prints or [], LIB, TODAY, self.root, self.root, GAPS, 14, fake_get(text))

    def test_outage_keeps_cache_and_stops_after_three_fetches(self):
        with patch.object(rq, 'get_json', side_effect=TimeoutError()) as fetch:
            rows, gaps, failures = rq.collect_calendar(dt.date.fromisoformat(DAY), TODAY, 0, str(self.root))
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(len(failures), 6)
        self.assertEqual(gaps[DAY], 'cached')
        self.assertEqual(rows[0]['symbol'], 'ACN')
        accepted, info, _ = self.replay('The next confirmed earnings date is Thursday, December 17, 2026.', rows)
        self.assertFalse(accepted)
        self.assertEqual(info['pending'][0]['slug'], 'acn')
        (self.root / 'queue.json').write_text(json.dumps(dict(items=[], recovery=info)))
        self.assertIn('acn', ms.queued_slugs(str(self.root)))

    def test_cache_does_not_turn_into_proof_by_aging(self):
        before = self.cache.read_bytes()
        for body in ({'data': None}, {'data': {'rows': None}}, {'data': {'rows': [], 'asOf': 'Fri, Dec 18, 2026'}}):
            with patch.object(rq, 'get_json', return_value=body) as fetch:
                rows, gaps, _ = rq.collect_calendar(dt.date.fromisoformat(DAY), TODAY + dt.timedelta(days=1), -8,
                                                    str(self.root))
            fetch.assert_called_once()
            self.assertEqual(gaps, GAPS)
            self.assertEqual(rows[0]['day'], DAY)
            self.assertEqual(before, self.cache.read_bytes())

    def test_reported_without_cache_and_dedup(self):
        rows, info, errors = self.replay(REPORTED)
        self.assertFalse(errors)
        self.assertEqual(rows[0]['timing'], 'pre')
        self.assertIn('ACN ' + DAY, info['sources'])
        fresh = dict(rows[0], eps=2.1, surprise_pct=15)
        rows, _, _ = self.replay('', [fresh])
        self.assertEqual(rows, [fresh])
        items, _ = rq.build_items(rows, LIB, TODAY, lambda *_: {})
        self.assertEqual(items[0]['tier'], 'T1')
        self.assertEqual(items[0]['t2'], '2026-12-18')

    def test_cache_actual_survives_backup_failure(self):
        actual = dict(eb.blank('ACN', DAY, 'pre'), eps=0.0)
        rows, _, errors = self.replay('broken page', [actual])
        self.assertEqual(rows, [actual])
        self.assertTrue(errors)

    def test_issuer_release_only_until_covered(self):
        repo = Path(__file__).resolve().parents[2]
        rows, info, _ = eb.reconcile([], LIB, TODAY, self.root, repo, GAPS, 14, fake_get(''))
        self.assertEqual(len(rows), 1)
        self.assertIn('accenture.com', info['sources']['ACN ' + DAY])
        updated = {'ACN': dict(LIB['ACN'], as_of='2026-12-18')}
        rows, _, _ = eb.reconcile([], updated, TODAY, self.root, repo, {}, 14)
        self.assertFalse(rows)

    def test_provisional_schedule_is_private(self):
        future = eb.blank('ACN', '2026-12-28', 'pre')
        rows, info, _ = eb.reconcile([future], LIB, TODAY, self.root, self.root, {'2026-12-28': 'cached'}, 14,
                                     fake_get('The next confirmed earnings date is Monday, December 28, 2026.'))
        self.assertEqual(info['schedules'], [dict(ticker='ACN', day='2026-12-28')])
        self.assertFalse(rows)
