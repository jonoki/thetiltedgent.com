"""Unit tests for the card data: style tags, head office, the what-changed box (style_tags, headoffice, card_tags, manifest).   Run: py -3 tools/run_checks.py"""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from typing import Any, cast

from tests.fixtures import PAGE
import card_tags
import headoffice
import manifest
import style_tags
import reportlib as rl
import repodata as rd


class StyleTagInputs(unittest.TestCase):
    def test_quantile_and_rank_set_the_twenty_percent_cutoffs(self):
        vals = [1, 2, 3, 4, 5]
        self.assertEqual(style_tags.quantile(vals, 0.2), 1.8)
        self.assertEqual(style_tags.quantile(vals, 0.8), 4.2)
        self.assertEqual(style_tags.pct_rank(4, vals), 60)   # share strictly below, in %

    def test_fin_table_reads_the_metrics_table_cells(self):
        page = PAGE.replace('<tr><td>EPS (TTM)</td>', '<tr><td>Revenue Growth</td><td>12.5%</td></tr><tr><td>Beta</td><td>1.10</td></tr><tr><td>EPS (TTM)</td>')
        self.assertEqual(rl.fin_table(page), {'pe_trailing': '24.1x', 'revenue_growth': '12.5%', 'beta': '1.10'})
        # a segment table can come first: every fin-table is read, and a page with none falls back to all its tables
        two = ('<table class="fin-table"><tr><td>Pharma</td><td>+12%</td></tr></table>'
               '<table class="fin-table"><tr><td>Beta (5Y)</td><td>1.1</td></tr></table>'
               '<table><tr><td>Beta</td><td>9.9</td></tr></table>')
        self.assertEqual(rl.fin_table(two), {'beta': '1.1'})
        self.assertEqual(rl.fin_table('<table><tr><td>Beta</td><td>1.1</td></tr></table>'), {'beta': '1.1'})

    def test_tag_inputs_prefer_the_card_and_fall_back_to_the_table_pe(self):
        r: rd.ReportRecord = {'ticker': 'ACM', 'industry': 'BANKS - REGIONAL', 'as_of': '2026-09-21', 'price': 50.0, 'w52': [40.0, 100.0],
             'market_cap': '$250.0B', 'fcf': '$20.0B', 'eps_ttm': '$2.00', 'yield_pct': 3.1,
             'fin_table': {'pe_trailing': '25.0x', 'beta': '0.8'}}
        card: rd.IndexCard = {'ticker': 'ACME', 'card_name': 'Acme', 'card_industry': 'SOFTWARE', 'card_sector_key': None,
                              'indices': {'sp500_added': '2001-01-01', 'ndx': False, 'dow30_added': None,
                                          'global_exchange': None}}
        d = style_tags.tag_inputs('acme', r, card)
        self.assertEqual((d['ticker'], d['industry'], d['sp500'], d['pe'], d['beta']), ('ACME', 'SOFTWARE', True, 25.0, 0.8))
        self.assertEqual((d['mcap'], d['fcf_yield'], d['w52_high']), (250e9, 8.0, 100.0))
        self.assertEqual(d['raw']['pe_tbl'], '25.0x')                          # the page text stays traceable
        r = {k: v for k, v in r.items() if k != 'fin_table'}                   # type: ignore[assignment]
        d = style_tags.tag_inputs('acme', r, None)
        self.assertEqual((d['ticker'], d['sp500'], d['fcf_yield'], d['pe']), ('ACM', False, None, None))   # banks: no FCF yield


class StyleTagRules(unittest.TestCase):
    TH: style_tags.Thresholds = {'value_pe_max': 15.0, 'pe_median': 22.0, 'growth_revg_min': 12.0, 'revg_median': 5.0,
          'income_yield_min': 3.0, 'yield_median': 1.5, 'cash_fcfy_min': 6.0, 'fcfy_median': 3.5,
          'steady_beta_max': 0.7, 'rollercoaster_beta_min': 1.4, 'quality_roic_min': 20.0, 'roic_median': 10.0,
          'quality_de_max': 1.0, 'giant_mcap_min': 200e9, 'beaten_down_ratio': 0.6}
    RANKS = [1.0, 5.0, 10.0, 20.0, 30.0]
    U: style_tags.Universe = {'pe': RANKS, 'revg': RANKS, 'yield': RANKS, 'fcf_yield': RANKS, 'beta': RANKS, 'roic': RANKS}

    @staticmethod
    def inputs(**kw: Any) -> rd.TagInputs:
        d: dict[str, Any] = {'slug': 'acme', 'ticker': 'ACME', 'as_of': '2026-09-21', 'industry': 'SOFTWARE', 'sp500': True,
             'raw': {'eps_ttm': '$2.00', 'market_cap': '$250.0B'}, 'price': 90.0, 'w52_high': 100.0, 'mcap': 50e9,
             'fcf': None, 'eps': 2.0, 'pe': 20.0, 'yield': None, 'revg': 5.0, 'roic': None, 'de': None, 'beta': 1.0,
             'fcf_yield': None}
        d.update(kw)
        return cast(rd.TagInputs, d)

    def tags(self, **kw: Any) -> list[str]:
        return [t for t, _ in style_tags.tags_for(self.inputs(**kw), self.TH, self.U)]

    def test_each_tag_at_its_cutoff(self):
        self.assertEqual(self.tags(), [])
        self.assertEqual(self.tags(pe=15.0), ['Value'])
        self.assertEqual(self.tags(pe=15.0, eps=-1.0), ['Not yet profitable'])   # no Value tag for a loss-maker
        self.assertEqual(self.tags(revg=12.0), ['Growth'])
        self.assertEqual(self.tags(**{'yield': 3.0}), ['Income'])
        self.assertEqual(self.tags(fcf_yield=6.0), ['Cash machine'])
        self.assertEqual(self.tags(mcap=200e9), ['Giant'])
        self.assertEqual(self.tags(price=60.0), ['Beaten down'])
        self.assertEqual(self.tags(beta=0.7), ['Steady'])
        self.assertEqual(self.tags(beta=1.4), ['Rollercoaster'])
        self.assertEqual(self.tags(beta=None), [])

    def test_quality_needs_high_roic_low_debt_and_no_balance_sheet_business(self):
        self.assertEqual(self.tags(roic=20.0, de=0.5), ['Quality'])
        self.assertEqual(self.tags(roic=20.0, de=1.0), [])      # debt-to-equity must be under the cut-off
        self.assertEqual(self.tags(roic=20.0, de=-0.1), [])     # negative equity is not low debt
        self.assertEqual(self.tags(roic=20.0, de=0.5, industry='REIT - OFFICE'), [])
        self.assertEqual(self.tags(roic=20.0, de=0.5, industry='BANKS - REGIONAL'), [])

    def test_tooltips_carry_the_date_unless_there_is_none(self):
        (_, tip), = style_tags.tags_for(self.inputs(pe=15.0), self.TH, self.U)
        self.assertTrue(tip.endswith(' Figures as of Sep 21, 2026.'), tip)
        (_, tip), = style_tags.tags_for(self.inputs(pe=15.0, as_of=None), self.TH, self.U)
        self.assertTrue(tip.endswith('the cheapest 20%.'), tip)


class HeadOffice(unittest.TestCase):
    def label(self, hq):
        h = headoffice.hq_of('x', 'HQ: ' + hq)
        return h[0] if h else None

    def test_us_head_offices(self):
        for hq in ('Cupertino, California', 'Charleston, West Virginia', 'New York, New York', 'Providence, Rhode Island',
                   'Manchester, New Hampshire', 'Round Rock, TX 78682', 'Washington, D.C.'):
            self.assertEqual(self.label(hq), 'US-based', hq)

    def test_street_and_city_words_are_not_states(self):
        # the three live cards this regex used to tag US-based (fixed 26 Sep 2026)
        self.assertEqual(self.label('960-1 West Wen Yi Road, Yu Hang District, Hangzhou, China'), 'China-based')
        self.assertEqual(self.label('935 de La Gauchetière Street West, Montreal, Quebec'), 'Canada-based')
        self.assertEqual(self.label('Parkmore Business Park West, Ballybrit, Galway, Ireland'), 'Ireland-based')
        self.assertEqual(self.label('New Delhi, India'), 'India-based')
        self.assertEqual(self.label('Charlottetown, Prince Edward Island'), 'Canada-based')
        self.assertEqual(self.label('Chichester, West Sussex, England'), 'UK-based')

    def test_unreducible_text_gets_no_tag(self):
        self.assertIsNone(self.label('Offices across several continents and a registered seat elsewhere'))


class DeltaBox(unittest.TestCase):
    # a "what changed" box in the markup claude/briefs/REFRESH.md prescribes
    BOX = ('<section class="tg-d tg-d--fix" data-prior-as-of="2026-08-17" data-prior-price="994.79" '
           'data-as-of="2026-09-01" data-price="816.64">\n  <p class="tg-d-claim">It fell.</p>\n</section>')

    def test_the_box_round_trips_through_the_manifest_to_the_card(self):
        """A refresh writes the prior edition into the page; manifest reads it back; card_tags shows it."""
        warn: list[str] = []
        eds, state = manifest.editions(self.BOX, '2026-09-01', 816.64, warn)
        self.assertEqual((eds, state, warn), ([['2026-08-17', 994.79, 'previous edition'],
                                               ['2026-09-01', 816.64, 'refreshed']], 'fix', []))
        card = card_tags.card_for('acme', style=StyleTagRules.inputs(), record={'editions': eds}, text='', line=None,
                                  hand={}, logo=None)
        self.assertEqual(card['ed'], ('2026-09-01', '2026-08-17', 994.79))

    def test_a_prior_edition_that_is_not_earlier_is_flagged(self):
        warn: list[str] = []
        manifest.editions(self.BOX, '2026-08-17', 816.64, warn)
        self.assertEqual(warn, ['delta_box_prior_edition_not_earlier'])


class Thresholds(unittest.TestCase):
    def test_cutoffs_sit_at_the_20th_and_80th_percentiles(self):
        vals = [float(v) for v in range(1, 102)]                  # 1..101: 20th pct 21, 80th pct 81, median 51
        u: style_tags.Universe = {'pe': vals, 'revg': vals, 'yield': vals, 'fcf_yield': vals, 'beta': vals, 'roic': vals}
        th = style_tags.thresholds_for(u)
        self.assertEqual((th['value_pe_max'], th['pe_median'], th['growth_revg_min']), (21.0, 51.0, 81.0))   # cheap = bottom
        self.assertEqual((th['steady_beta_max'], th['rollercoaster_beta_min']), (21.0, 81.0))
        self.assertEqual((th['income_yield_min'], th['cash_fcfy_min'], th['quality_roic_min']), (81.0, 81.0, 81.0))
        self.assertEqual((th['giant_mcap_min'], th['quality_de_max']), (200e9, 1.0))

    def test_an_empty_universe_names_the_measure(self):
        vals = [1.0, 2.0]
        u: style_tags.Universe = {'pe': vals, 'revg': [], 'yield': vals, 'fcf_yield': vals, 'beta': vals, 'roic': vals}
        with self.assertRaisesRegex(ValueError, 'revg'):
            style_tags.thresholds_for(u)


class TagPipeline(unittest.TestCase):
    """manifest.py -> style_tags.py -> card_tags.py on a one-report fixture repo."""
    PAGE = PAGE.replace('<tr><td>EPS (TTM)</td>',
                        '<tr><td>Revenue Growth</td><td>+40%</td></tr><tr><td>ROIC</td><td>30%</td></tr>'
                        '<tr><td>Debt-to-Equity</td><td>0.4</td></tr><tr><td>Beta</td><td>2.0</td></tr>'
                        '<tr><td>Dividend Yield</td><td>3.0%</td></tr><tr><td>Free Cash Flow</td><td>$9.0B</td></tr>'
                        '<tr><td>EPS (TTM)</td>').replace(
                            '<div class="price-current">', '<div><span>Mkt Cap:</span> $100.0B</span></div><div class="price-current">')
    INDEX = ('<section class="sgroup" data-s="industrials"><a class="rep" data-sp="1999-01-01" href="acme_analysis.html">'
             '<span class="tick">ACME</span><h3>Acme</h3><span class="sect">WIDGETS</span><span class="ixrow"></span></a></section>')

    def test_the_three_writers_run_in_order(self):
        with tempfile.TemporaryDirectory() as repo:
            files = {'reports/index.html': self.INDEX, 'reports/acme_analysis.html': self.PAGE,
                     'data/card_lines.json': '{"acme": "Sells widgets."}', 'data/hand_tags.json': '{}',
                     'assets/logos/index.json': '{}'}
            for rel, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(repo, rel)), exist_ok=True)
                with open(os.path.join(repo, rel), 'w', encoding='utf-8') as fh:
                    fh.write(text)
            self.assertIn('style_tags.py', str(card_tags.main(['--repo', repo])))           # before style_tags.py has run
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(manifest.main(['--repo', repo]), 0)
                self.assertEqual(style_tags.main(['--repo', repo]), 0)
                self.assertEqual(card_tags.main(['--repo', repo]), 0)
            with open(os.path.join(repo, 'data', 'card_tags.json'), encoding='utf-8') as fh:
                card = json.load(fh)['cards']['acme']
        # the only S&P member is its own 20th and 80th percentile, so it meets both ends of every rank: Value and
        # Steady (checked before Rollercoaster) as well as Growth, Income, Cash machine and Quality
        self.assertEqual([t for t, _ in card['st']], ['Value', 'Growth', 'Income', 'Cash machine', 'Steady', 'Quality'])
        self.assertEqual((card['dv'], card['ln'], card['hq']), (3.0, 'Sells widgets.', ['US-based', 'Springfield, Illinois']))
        # the Stocks tab's sort keys: the header's Mkt Cap in whole US dollars, and the page's as-of
        self.assertEqual((card['mc'], card['ao']), (100_000_000_000, '2026-09-10'))

    def test_sort_keys_come_from_the_manifest_record(self):
        rec: rd.ReportRecord = {'market_cap_usd': 41.89e9, 'as_of': '2026-10-02'}
        card = card_tags.card_for('acme', style=StyleTagRules.inputs(), record=rec, text='', line=None, hand={}, logo=None)
        self.assertEqual((card['mc'], card['ao']), (41_890_000_000, '2026-10-02'))
        card = card_tags.card_for('acme', style=StyleTagRules.inputs(), record={}, text='', line=None, hand={}, logo=None)
        self.assertNotIn('mc', card)                       # no cap: the card sorts last
        self.assertNotIn('ao', card)

    def test_a_company_that_stopped_trading_carries_its_note(self):
        card = card_tags.card_for('kvue', style=StyleTagRules.inputs(), record={}, text='', line=None, hand={}, logo=None)
        self.assertEqual(card['gn'], rd.GONE_CARDS['kvue'])
        tag, note, start = card['gn']
        self.assertTrue(tag and note and re.fullmatch(r'\d{4}-\d{2}-\d{2}', start))
        self.assertNotIn('gn', card_tags.card_for('acme', style=StyleTagRules.inputs(), record={}, text='', line=None,
                                                  hand={}, logo=None))


class NewResults(unittest.TestCase):
    def test_prints_after_the_manifest_as_of_with_their_show_from_day(self):
        items = [{'slug': 'nke', 'ticker': 'NKE', 'as_of': '2026-08-20', 'release': '2026-10-01', 'timing': 'post'},
                 {'slug': 'pep', 'ticker': 'PEP', 'as_of': '2026-08-18', 'release': '2026-10-08', 'timing': 'pre'},
                 {'slug': 'mu', 'ticker': 'MU', 'as_of': '2026-08-10', 'release': '2026-09-30', 'timing': 'post'},
                 {'slug': 'zz', 'ticker': 'ZZ', 'as_of': '2026-10-02', 'release': '2026-10-02', 'timing': 'pre'}]
        records = {'nke': {'name': 'NIKE, Inc.', 'as_of': '2026-08-20'}, 'pep': {'name': 'PepsiCo, Inc.'},
                   'mu': {'as_of': '2026-10-02'}}   # MU refreshed after the queue ran
        self.assertEqual(card_tags.new_results(items, records), {
            'nke': ['2026-10-01', '2026-10-02', '2026-08-20', 'NIKE'],          # after the close: shown the next day
            'pep': ['2026-10-08', '2026-10-08', '2026-08-18', 'PepsiCo']})     # before the open: shown that day


class StyleTagsNeedTheNewManifest(unittest.TestCase):
    def test_a_manifest_without_fin_table_stops_the_run(self):
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, 'data', 'reports'))
            os.makedirs(os.path.join(repo, 'reports'))
            with open(os.path.join(repo, 'reports', 'index.html'), 'w', encoding='utf-8') as fh:
                fh.write('')
            with open(os.path.join(repo, 'data', 'reports.json'), 'w', encoding='utf-8') as fh:
                json.dump({'shards': {'x': 'data/reports/x.json'}}, fh)
            with open(os.path.join(repo, 'data', 'reports', 'x.json'), 'w', encoding='utf-8') as fh:
                json.dump({'reports': [{'slug': 'acme', 'price': 1.0}]}, fh)
            self.assertIn('manifest.py', str(style_tags.main(['--repo', repo])))


if __name__ == '__main__':
    unittest.main()
