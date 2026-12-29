"""Unit tests for seo.py: report titles, head block and return bar (Oki, 12 Dec 2026).
Run: py -3 tools/run_checks.py"""
import json
import re
import unittest

import reportlib as rl
import seo

PAGE = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<style>body{{}}</style>
</head>
<body>
<div class="banner">Static data as of December 4, 2026 — prices will not update</div>
<p>Body.</p>
</body>
</html>
'''


def report(slug='aapl', family=None):
    rel = f'reports/{family + "/" if family else ""}{slug}_analysis.html'
    return seo.Report(rel, rel, slug, family)


class Titles(unittest.TestCase):
    def test_contract_form_gains_date_and_brand(self):
        self.assertEqual(seo.full_title(seo.base_title('AAPL — Apple Inc. | Stock Analysis', 'aapl'), '2026-12-04'),
                         'AAPL — Apple Inc. | Stock Analysis, Dec 2026 | The Tilted Gent')

    def test_older_forms_are_put_in_contract_form(self):
        self.assertEqual(seo.base_title('2222.SR — Saudi Arabian Oil Company (ARAMCO) — Stock Analysis', 'aramco'),
                         '2222.SR — Saudi Arabian Oil Company | Stock Analysis')
        self.assertEqual(seo.base_title('UnitedHealth Group (UNH) — Comprehensive Analysis', 'unh'),
                         'UNH — UnitedHealth Group | Comprehensive Analysis')

    def test_suffix_is_replaced_not_stacked(self):
        self.assertEqual(seo.base_title('AAPL — Apple Inc. | Stock Analysis, Nov 2026 | The Tilted Gent', 'aapl'),
                         'AAPL — Apple Inc. | Stock Analysis')

    def test_parse_title_still_reads_ticker_and_name(self):
        t = '<title>VOO — Vanguard S&amp;P 500 ETF | ETF Analysis, Dec 2026 | The Tilted Gent</title>'
        self.assertEqual(rl.parse_title(t), ('VOO', 'Vanguard S&P 500 ETF'))


class Rewrite(unittest.TestCase):
    def setUp(self):
        self.page = PAGE.format(title='AAPL — Apple Inc. | Stock Analysis')
        self.lines = {'aapl': 'Apple sells iPhones.'}

    def test_idempotent(self):
        once = seo.rewrite_report(report(), self.page, self.lines, {})
        self.assertEqual(seo.rewrite_report(report(), once, self.lines, {}), once)
        self.assertEqual(once.count('<!-- tg-seo -->'), 1)
        self.assertEqual(once.count('<!-- tg-return -->'), 1)

    def test_head_block(self):
        t = seo.rewrite_report(report(), self.page, self.lines, {'aapl': '2026-09-01'})
        self.assertIn('<meta name="description" content="Apple sells iPhones. Analysis with data as of December 4, 2026.">', t)
        self.assertIn('<link rel="canonical" href="https://thetiltedgent.com/reports/aapl_analysis.html">', t)
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', t).group(1))
        art, trail = ld['@graph']
        self.assertEqual((art['datePublished'], art['dateModified']), ('2026-09-01', '2026-12-04'))
        self.assertEqual(art['about'], {'@type': 'Corporation', 'name': 'Apple Inc.', 'tickerSymbol': 'AAPL'})
        self.assertEqual(art['author'], {'@type': 'Organization', 'name': 'The Tilted Gent', 'url': 'https://thetiltedgent.com/about/'})
        self.assertEqual([i['name'] for i in trail['itemListElement']], ['The Tilted Gent', 'Reports', 'Stocks', 'AAPL'])

    def test_no_site_nav_marker(self):   # verify.py fails any report containing tg-sitenav
        self.assertNotIn('tg-sitenav', seo.rewrite_report(report(), self.page, self.lines, {}))

    def test_return_bar_removed_in_a_frame(self):
        t = seo.rewrite_report(report(), self.page, self.lines, {})
        self.assertRegex(t, r'<body>\n<!-- tg-return -->\n<div id="tg-return"')
        self.assertIn("if(self!==top)", t)

    def test_return_bar_links_the_methodology_outside_the_breadcrumb(self):
        bar = seo.return_bar(report(), 'AAPL')
        self.assertIn('</nav><a href="/methodology/"', bar)
        self.assertIn('>How this report was made</a></div>', bar)

    def test_indicator_trail_goes_through_learn(self):
        page = PAGE.format(title='CPI — US Consumer Price Index | Economic Indicator')
        t = seo.rewrite_report(report('cpi', 'indicators'), page, {}, {})
        self.assertIn('href="/learn/indicators/"', t)
        self.assertIn('Economic indicator with data as of', t)

    def test_no_date_is_an_error(self):
        with self.assertRaises(ValueError):
            seo.rewrite_report(report(), '<title>AAPL — Apple | Stock Analysis</title><body>', self.lines, {})


class Chrome(unittest.TestCase):
    def test_tags_added_once(self):
        page = '<title>Learn — The Tilted Gent</title>\n<meta name="description" content="Plain English.">\n'
        once = seo.chrome_tags('learn/index.html', page)
        self.assertIn('<link rel="canonical" href="https://thetiltedgent.com/learn/">', once)
        self.assertIn('<meta property="og:title" content="Learn — The Tilted Gent">', once)
        self.assertEqual(seo.chrome_tags('learn/index.html', once), once)

    def test_about_page_jsonld_written_once(self):
        page = '<head><title>The Gent</title>\n<meta name="description" content="Who runs it.">\n</head><body></body>'
        once = seo.chrome_tags('about/index.html', page)
        self.assertEqual(seo.chrome_tags('about/index.html', once), once)
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', once).group(1))
        self.assertEqual([g['@type'] for g in ld['@graph']], ['AboutPage', 'Organization'])
        self.assertNotIn('Person', once)

    def test_urls(self):
        self.assertEqual(seo.url_of('index.html'), 'https://thetiltedgent.com/')
        self.assertEqual(seo.url_of('tables/craps.html'), 'https://thetiltedgent.com/tables/craps.html')


if __name__ == '__main__':
    unittest.main()
