"""Unit tests for move_scan.py: which reports get a price-move T1 (Oki, 11 Dec 2026).
Run: py -3 tools/run_checks.py"""
import datetime
import json
import os
import tempfile
import unittest
import unittest.mock

import auto_refresh as ar
import move_scan as ms

D = datetime.date


def rec(slug, price, as_of='2026-11-02', **kw):
    return {'slug': slug, 'ticker': slug.upper(), 'price': price, 'as_of': as_of, **kw}


RECORDS = {
    'nvda': rec('nvda', 100.0, ndx=True),                                      # important: Nasdaq-100
    'cat': rec('cat', 100.0, dow30_added='1991-05-06'),                        # important: Dow
    'big': rec('big', 100.0, sp500_added='2000-01-01', market_cap_usd=9e12),   # important: top S&P 500 by cap
    'small': rec('small', 100.0, sp500_added='2000-01-01', market_cap_usd=1e9),
    'abroad': rec('abroad', 100.0),
    'queued': rec('queued', 100.0, ndx=True),
    'kvue': rec('kvue', 100.0),
}


def closes(moves):
    """Closes on the banner date and two sessions after; the last is banner * (1 + move)."""
    def get(slug, _ticker):
        if slug not in moves:
            raise OSError('no data')
        return {D(2026, 11, 2): 100.0, D(2026, 12, 9): 99.0, D(2026, 12, 10): 100.0 * (1 + moves[slug] / 100)}
    return get


class Scan(unittest.TestCase):
    def setUp(self):
        p = unittest.mock.patch.object(ms, 'TOP_SP500', 1)   # 'big' is the one largest S&P 500 member here
        p.start()
        self.addCleanup(p.stop)

    def test_important_companies(self):
        self.assertEqual(ms.important_slugs(RECORDS), {'nvda', 'cat', 'big', 'queued'})

    def test_ten_percent_for_important_twenty_for_the_rest(self):
        moves, failures = ms.scan(RECORDS, set(), closes({'nvda': -14.0, 'cat': 9.9, 'big': 10.0, 'small': -19.9,
                                                          'abroad': 21.0, 'queued': 0, 'kvue': 0}), workers=1)
        self.assertEqual([(m['slug'], m['move_pct'], m['important']) for m in moves],
                         [('abroad', 21.0, False), ('nvda', -14.0, True), ('big', 10.0, True)])
        self.assertEqual(moves[0]['price_date'], '2026-12-10')
        self.assertEqual(failures, [])

    def test_results_due_and_left_companies_are_skipped(self):
        with unittest.mock.patch.object(ms.rd, 'LEFT_INDEX', {'kvue': '2026-11-02'}):
            moves, _ = ms.scan(RECORDS, {'queued'}, closes({s: 50.0 for s in RECORDS}), workers=1)
        self.assertNotIn('queued', [m['slug'] for m in moves])   # its earnings refresh covers it
        self.assertNotIn('kvue', [m['slug'] for m in moves])

    def test_a_failed_fetch_is_reported_not_fatal(self):
        moves, failures = ms.scan(RECORDS, set(), closes({'nvda': -30.0}), workers=1)
        self.assertEqual([m['slug'] for m in moves], ['nvda'])
        self.assertTrue(any(f.startswith('cat: OSError') for f in failures))

    def test_no_close_after_the_banner_is_no_move(self):
        moves, _ = ms.scan({'nvda': rec('nvda', 100.0, as_of='2026-12-10', ndx=True)}, set(),
                           closes({'nvda': -30.0}), workers=1)
        self.assertEqual(moves, [])

    def test_a_split_sized_move_is_flagged(self):
        moves, _ = ms.scan(RECORDS, set(), closes({'nvda': -92.4}), workers=1)
        self.assertIn('stock split', moves[0]['why'])
        item = {'move_pct': -92.4, 'banner_price': 100.0, 'as_of': '2026-11-02', 'price_date': '2026-12-10'}
        self.assertIn('stock split', ar.move_brief(item))
        self.assertNotIn('stock split', ar.move_brief({**item, 'move_pct': -14.0}))

    def test_written_list_feeds_the_runner(self):
        moves, _ = ms.scan(RECORDS, set(), closes({'nvda': -14.0}), workers=1)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'moves.json')
            ms.write(path, moves, [])
            with open(path, encoding='utf-8') as fh:
                self.assertIn('10%+', json.load(fh)['reason'])
            its = ar.move_items(path, RECORDS)
        self.assertEqual([(i['slug'], i['tier'], i['kind'], i['release']) for i in its],
                         [('nvda', 'T1', 'move', 'move-2026-11-02')])


class DailyRun(unittest.TestCase):
    def test_moves_join_the_t1_run_without_duplicates_and_a_failed_scan_is_not_fatal(self):
        with tempfile.TemporaryDirectory() as q:
            with open(os.path.join(q, 'queue.json'), 'w', encoding='utf-8') as fh:
                json.dump({'items': []}, fh)
            with unittest.mock.patch.object(ar.rd, 'load_report_records', return_value=RECORDS), \
                    unittest.mock.patch.object(ms.rq, 'daily_closes', closes({'nvda': -14.0, 'cat': 12.0})), \
                    unittest.mock.patch.object(ms, 'TOP_SP500', 1):
                work = ar.price_moves('wt', q, {}, taken={'cat'})
                self.assertEqual([i['slug'] for i in work], ['nvda'])
                self.assertTrue(os.path.exists(os.path.join(q, 'moves.json')))
                out = ar.price_moves('wt', q, {'nvda': {'move-2026-11-02': ar.MAX_ATTEMPTS}}, taken=set())
                self.assertEqual([i['slug'] for i in out], ['cat'])   # out of attempts on this edition
            with unittest.mock.patch.object(ar.rd, 'load_report_records', side_effect=OSError('boom')):
                self.assertEqual(ar.price_moves('wt', q, {}, set()), [])


if __name__ == '__main__':
    unittest.main()
