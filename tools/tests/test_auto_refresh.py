"""Unit tests for auto_refresh.py: choosing the work, the prompts, reading the checker's return.
Run: py -3 tools/run_checks.py"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock

import auto_refresh as ar


def item(slug, tier, status='due', release='2026-09-23', triggers=()):
    return {'slug': slug, 'ticker': slug.upper(), 'tier': tier, 'status': status, 'release': release,
            'as_of': '2026-09-04', 'timing': 'pre', 't2': '2026-09-24', 'triggers': list(triggers), 'eps': 1.39,
            'eps_forecast': 1.35, 'surprise_pct': 2.96, 'first_move_pct': -3.44, 'fiscal_quarter': 'Aug/2026'}


class Select(unittest.TestCase):
    def test_t1_always_t2_capped(self):
        items = [item('a', 'T2', release='2026-09-20'), item('b', 'T1', triggers=['Nasdaq-100']),
                 item('c', 'T2', release='2026-09-22'), item('d', 'T2', 'overdue', '2026-09-10'),
                 item('e', 'T1', 'waiting'), item('f', 'T2', 'upcoming')]
        self.assertEqual([i['slug'] for i in ar.select(items, {}, t2_cap=2)], ['b', 'd', 'a'])   # overdue T2 first

    def test_tiers(self):   # daily run: T1 only; Monday run: T2 only (Oki, 2 Oct 2026)
        items = [item('a', 'T2', release='2026-09-20'), item('b', 'T1'), item('c', 'T2', 'overdue', '2026-09-10')]
        self.assertEqual([i['slug'] for i in ar.select(items, {}, tiers=('T1',))], ['b'])
        self.assertEqual([i['slug'] for i in ar.select(items, {}, t2_cap=20, tiers=('T2',))], ['c', 'a'])
        self.assertEqual([i['slug'] for i in ar.select(items, {}, t2_cap=0, tiers=('T2',))], ['c', 'a'])   # 0 = no cap
        self.assertEqual((ar.jobs_for(3), ar.jobs_for(9), ar.jobs_for(30), ar.jobs_for(30, 2)), (3, 8, 8, 2))

    def test_attempts_and_only(self):
        items = [item('a', 'T1'), item('b', 'T1')]
        self.assertEqual([i['slug'] for i in ar.select(items, {'a': {'2026-09-23': 2}})], ['b'])
        self.assertEqual([i['slug'] for i in ar.select(items, {'a': {'2026-06-01': 2}})], ['a', 'b'])   # older print
        self.assertEqual([i['slug'] for i in ar.select(items, {}, only=['a'])], ['a'])


class Prompts(unittest.TestCase):
    def test_builder(self):
        p = ar.builder_prompt(item('ctas', 'T1', triggers=['Nasdaq-100']), 'C:/wt')
        for s in ('reports/ctas_analysis.html', 'WORKING REPO (overrides the REPO line in the briefs): C:/wt',
                  'T1 (Nasdaq-100)', 'EPS 1.39 vs consensus 1.35', '-3.44%', 'No git commands', ar.UNATTENDED):
            self.assertIn(s, p)

    def test_checker(self):
        p = ar.checker_prompt(item('gis', 'T2'), 'C:/wt', 'x' * 20000)
        self.assertIn(ar.UNATTENDED, p)
        self.assertIn('VERDICT line', p)
        self.assertLess(p.count('x'), 15100)   # the builder's return is truncated

    def test_reading_the_checker(self):
        self.assertTrue(ar.verdict_hold('**VERDICT: HOLD** — the release is not out'))
        self.assertFalse(ar.verdict_hold('VERDICT: PUBLISH. Eleven corrections'))
        self.assertEqual(ar.built_tier('2. **Tier T1.** The trigger is new guidance', 'T2'), 'T1')   # FDS, 2 Oct 2026
        self.assertEqual(ar.built_tier('2. Tier: T2. None of the triggers fired', 'T1'), 'T2')
        self.assertEqual(ar.built_tier('no tier line', 'T2'), 'T2')
        self.assertIn('no &&', ar.ONE_COMMAND)
        self.assertEqual(ar.pitfall_lines('Result\nPITFALLS: F:x; G:y\nSources'), ['PITFALLS: F:x; G:y'])
        listed = 'Fixed.\n\n**PITFALLS:**\n\n- D: cut quote\n- F: FCF > OCF\n\nSources: x'   # PNC, 19 Oct 2026
        self.assertEqual(ar.pitfall_lines(listed), ['**PITFALLS:** · D: cut quote · F: FCF > OCF'])
        self.assertEqual(ar.pitfall_lines('PITFALLS:\nnone this time'), ['PITFALLS:'])


class Moves(unittest.TestCase):   # price-move T1 run outside the earnings queue (Oki, 2 Nov 2026)
    RECORDS = {'mrvl': {'slug': 'mrvl', 'ticker': 'MRVL', 'as_of': '2026-09-21', 'price': 257.38},
               'acn': {'slug': 'acn', 'ticker': 'ACN', 'as_of': '2026-10-02', 'price': 198.9}}

    def items(self, listed):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'moves.json')
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump({'items': listed}, fh)
            return ar.move_items(path, self.RECORDS)

    def test_items_select_as_t1(self):
        its = self.items([{'slug': 'mrvl', 'move_pct': -33.4, 'price_date': '2026-11-02'},
                          {'slug': 'acn', 'move_pct': 31.2, 'price_date': '2026-11-02'}])
        self.assertEqual([(i['ticker'], i['tier'], i['release']) for i in its],
                         [('MRVL', 'T1', 'move-2026-09-21'), ('ACN', 'T1', 'move-2026-10-02')])
        self.assertEqual([i['slug'] for i in ar.select(its, {'acn': {'move-2026-10-02': 2}}, tiers=('T1',))], ['mrvl'])
        with self.assertRaises(ValueError):
            self.items([{'slug': 'nope', 'move_pct': 20.0, 'price_date': '2026-11-02'}])

    def test_prompts(self):
        i = self.items([{'slug': 'mrvl', 'move_pct': -33.4, 'price_date': '2026-11-02'}])[0]
        b = ar.builder_prompt(i, 'C:/wt')
        for s in ('Price-move refresh of ONE report: MRVL', '-33.4%', '257.38 at the 2026-09-21 close', 'tg-d--price',
                  'Updated after the move', 'The tier is T1', 'WORKING REPO (overrides the REPO line in the briefs): C:/wt'):
            self.assertIn(s, b)
        self.assertNotIn('Print: released', b)
        c = ar.checker_prompt(i, 'C:/wt', 'result')
        self.assertIn('T1 price-move refresh (previous as-of 2026-09-21)', c)
        self.assertIn("'price move with no news found: do not refresh' does not apply", c)
        self.assertNotIn('price-move', ar.checker_prompt(item('gis', 'T2'), 'C:/wt', 'r'))   # earnings runs unchanged
        self.assertEqual(ar.run_id('2026-11-02', ('T1',), moves=True), '2026-11-02-moves')

    def test_lane(self):   # its own worktree, branch and lock; the scheduled runs keep theirs
        saved = (ar.BRANCH, ar.WORKTREE, ar.LOCK_NAME)
        try:
            ar.use_lane('moves')
            self.assertEqual((ar.BRANCH, ar.LOCK_NAME), ('claude/auto-refresh-moves', 'run-moves.lock'))
            self.assertTrue(ar.WORKTREE.endswith('auto-refresh-moves'))
            with self.assertRaises(ValueError):
                ar.use_lane('../x')
        finally:
            ar.BRANCH, ar.WORKTREE, ar.LOCK_NAME = saved


class DataLayer(unittest.TestCase):
    """--data-layer (opt-in): the pre-pass before the builder, the post-pass before the checker, the facts gate."""
    DATA: ar.DataLayer = {'facts': 'C:/runs/ctas/facts.json', 'stale': 'C:/runs/ctas/stale_hits.txt',
                          'summary': 'ctas: as-of 2026-10-01 … left to the builder: change (prose variant)'}

    def test_prompts_unchanged_without_it(self):
        i = item('ctas', 'T1')
        self.assertNotIn('DATA LAYER', ar.builder_prompt(i, 'C:/wt'))
        self.assertEqual(ar.builder_prompt(i, 'C:/wt'), ar.builder_prompt(i, 'C:/wt', None))
        self.assertNotIn('DATA LAYER', ar.checker_prompt(i, 'C:/wt', 'r'))

    def test_builder_prompt(self):
        p = ar.builder_prompt(item('ctas', 'T1'), 'C:/wt', self.DATA)
        for s in ('already updated from C:/runs/ctas/facts.json', "Don't refetch prices", 'use facts.json for every '
                  'price-derived number', 'fix every line listed in C:/runs/ctas/stale_hits.txt',
                  'left to the builder: change (prose variant)', 'EPS (TTM) cell', 'fixed_points',
                  'trimmed to the five-year window', 'Rule A: sweep', '`tg-d--fix`'):
            self.assertIn(s, p)

    def test_checker_prompt(self):
        p = ar.checker_prompt(item('ctas', 'T1'), 'C:/wt', 'r', 'ctas: post-pass FAIL\n  MISMATCH header price')
        self.assertIn('spot-check two', p)
        self.assertIn('MISMATCH header price', p)
        self.assertIn('facts.json fixed_points', p)
        self.assertIn('(rule A)', p)

    def test_commands(self):
        pre = ar.data_layer_cmd('ctas', 'C:/o')
        self.assertEqual(pre[1:], ['tools/refresh_data.py', 'ctas', '--as-of', 'auto', '--out', 'C:/o', '--write',
                                   '--fix-points'])
        self.assertEqual(ar.data_layer_cmd('ctas', 'C:/o', post=True)[1:],
                         ['tools/refresh_data.py', 'ctas', '--post', '--out', 'C:/o'])
        self.assertEqual(ar.data_layer_cmd('ctas', 'C:/o', post=True, check=True)[-1], '--check')

    def test_gate_holds_the_page_to_its_facts(self):
        calls = []

        def fake_run(cmd, cwd, timeout=0):
            calls.append(cmd)
            if 'verify.py' in cmd[1]:
                return subprocess.CompletedProcess(cmd, 0, 'PASS ctas_analysis.html', '')
            if 'chart_audit.py' in cmd[1]:
                return subprocess.CompletedProcess(cmd, 0, 'reports 1 | errors 0 | WRONG points >3% vs x: 0 | y', '')
            return subprocess.CompletedProcess(cmd, 1, 'ctas: post-pass FAIL\n  MISMATCH header price 1 != 2\n', '')
        with tempfile.TemporaryDirectory() as wt, unittest.mock.patch.object(ar, 'run', fake_run):
            os.makedirs(os.path.join(wt, 'reports'))
            with open(os.path.join(wt, 'reports', 'ctas_analysis.html'), 'wb') as fh:
                fh.write(b'<html>\n</html>\n')
            self.assertTrue(ar.gates(wt, 'ctas')[0])                    # without the data layer: as before
            self.assertEqual(len(calls), 2)
            ok, why = ar.gates(wt, 'ctas', 'C:/o')
            self.assertFalse(ok)
            self.assertIn('facts MISMATCH: MISMATCH header price 1 != 2', why)
            self.assertEqual(calls[-1][-1], '--check')

    def test_summary_names_it(self):
        o: ar.Outcome = {'slug': 'ctas', 'ticker': 'CTAS', 'tier': 'T1', 'verdict': 'committed', 'detail': 'ok',
                         'cost_usd': 1.0, 'usage': [], 'denials': [], 'pitfalls': [], 'data_layer': 'used'}
        self.assertIn('data layer used', ar.summary_md('2026-10-02', [o], [], []))
        self.assertNotIn('data layer', ar.summary_md('2026-10-02', [{**o, 'data_layer': 'off'}], [], []))


def asset_repo(d, pages):
    """A repo with one minimal report per (family, slug, banner date or None)."""
    for fam, slug, date in pages:
        banner = f'Static data as of {date} (Friday close)' if date else 'no banner'
        os.makedirs(os.path.join(d, 'reports', fam), exist_ok=True)
        with open(os.path.join(d, 'reports', fam, f'{slug}_analysis.html'), 'w', encoding='utf-8') as fh:
            fh.write(f'<title>{slug.upper()} — Test fund | ETF Analysis</title>\n<div>{banner}</div>\n')


class Assets(unittest.TestCase):
    """--assets: the monthly numbers-only refresh of the ETF, crypto, bond & cash and indicator reports (Oki, 8 Oct 2026)."""
    PAGES = [('etf', 'voo', 'October 5, 2026'), ('etf', 'xeqt', 'October 6, 2026'), ('crypto', 'btc', 'September 22, 2026'),
             ('fixed', 'ust10y', 'September 23, 2026'), ('fixed', 'ust5y', None), ('indicators', 'cpi', 'September 30, 2026'),
             ('fixed', 'sofr', 'August 3, 2026')]   # fixed/sofr is a redirect stub since it moved (MOVED_REPORTS): skipped
    TODAY = __import__('datetime').date(2026, 11, 2)

    def items(self):
        with tempfile.TemporaryDirectory() as d:
            asset_repo(d, self.PAGES)
            return ar.asset_items(d, self.TODAY)

    def test_items(self):
        by = {i['slug']: i for i in self.items()}
        self.assertEqual(set(by), {'etf/voo', 'etf/xeqt', 'crypto/btc', 'fixed/ust10y', 'fixed/ust5y', 'indicators/cpi'})
        self.assertEqual((by['etf/voo']['ticker'], by['etf/voo']['as_of'], by['etf/voo']['age_days']), ('VOO', '2026-10-05', 28))
        self.assertEqual((by['etf/voo']['release'], by['etf/voo']['run_date']), ('2026-11', '2026-11-02'))
        self.assertIsNone(by['fixed/ust5y']['age_days'])   # no readable banner: never selected
        self.assertEqual(set(ar.FAMILY_NAME), set(ar.rd.ASSET_FAMILIES))

    def test_age_threshold_and_order(self):
        items = self.items()
        self.assertEqual([i['slug'] for i in ar.select_assets(items, {})],   # 28 days due, 27 not; oldest first
                         ['crypto/btc', 'fixed/ust10y', 'indicators/cpi', 'etf/voo'])
        self.assertEqual([i['slug'] for i in ar.select_assets(items, {}, min_age=27)][-1], 'etf/xeqt')
        self.assertEqual(ar.select_assets(items, {}, min_age=60), [])

    def test_families_only_attempts(self):
        items = self.items()
        self.assertEqual([i['slug'] for i in ar.select_assets(items, {}, families=('etf',))], ['etf/voo'])
        self.assertEqual([i['slug'] for i in ar.select_assets(items, {}, families=('fixed', 'crypto'))],
                         ['crypto/btc', 'fixed/ust10y'])
        self.assertEqual([i['slug'] for i in ar.select_assets(items, {}, only=['voo', 'crypto/btc'])], ['crypto/btc', 'etf/voo'])
        spent = {'etf/voo': {'2026-11': 2}}
        self.assertNotIn('etf/voo', [i['slug'] for i in ar.select_assets(items, spent)])
        self.assertIn('etf/voo', [i['slug'] for i in ar.select_assets(items, {'etf/voo': {'2026-10': 2}})])  # new month

    def test_prompts(self):
        by = {i['slug']: i for i in self.items()}
        p = ar.asset_builder_prompt(by['etf/voo'], 'C:/wt')
        for s in (ar.ASSET_BRIEF, 'reports/etf/voo_analysis.html', 'WORKING REPO (overrides the REPO line in the briefs): C:/wt',
                  'claude/PITFALL_RULES.md', 'current as-of 2026-10-05', 'Run date 2026-11-02', 'NO CHANGE',
                  '`py -3 tools/chart_audit.py etf/voo`', 'ttgref_etf_voo/', 'never $TEMP', 'No git commands', ar.UNATTENDED):
            self.assertIn(s, p)
        bond = ar.asset_builder_prompt(by['fixed/ust10y'], 'C:/wt')
        self.assertIn('reports/fixed/ust10y_analysis.html', bond)
        self.assertNotIn('chart_audit', bond)          # bond pages chart yields
        self.assertIn('official daily file', bond)
        ind = ar.asset_builder_prompt(by['indicators/cpi'], 'C:/wt')
        for s in ('ONE economic indicator report', 'reports/indicators/cpi_analysis.html',
                  '`py -3 tools/indicator_audit.py indicators/cpi`', 'latest release (economic indicator)'):
            self.assertIn(s, ind)
        self.assertNotIn('chart_audit', ind)
        c = ar.asset_checker_prompt(by['crypto/btc'], 'C:/wt', 'x' * 20000)
        for s in (ar.ASSET_BRIEF, '"Checker" section', 'reports/crypto/btc_analysis.html', 'VERDICT line', 'PITFALLS:',
                  'ttgchk_crypto_btc/', 'never $TEMP', 'chart_audit.py crypto/btc'):
            self.assertIn(s, c)
        self.assertLess(c.count('x'), 15100)

    def test_summary_naming(self):
        self.assertEqual(ar.run_id('2026-11-02', assets=True), '2026-11-02-assets')
        self.assertEqual(ar.run_id('2026-11-02'), '2026-11-02')                # the stock runs as before
        self.assertEqual(ar.run_id('2026-11-02', ('T2',)), '2026-11-02-T2')
        o: ar.Outcome = {'slug': 'etf/voo', 'ticker': 'VOO', 'tier': 'etf', 'verdict': 'committed', 'detail': 'ok',
                         'cost_usd': 1.0, 'usage': [], 'denials': [], 'pitfalls': [], 'data_layer': 'off'}
        w = {'ticker': 'XEQT', 'slug': 'etf/xeqt', 'as_of': '2026-09-23'}
        md = ar.summary_md('2026-11-02', [o], [w], ['- etf: 2 reports · 1 to refresh'], assets=True)
        self.assertTrue(md.startswith('# Asset refresh (monthly, numbers only) — 2026-11-02'))
        self.assertIn('- XEQT (etf/xeqt) as-of 2026-09-23', md)
        self.assertNotIn('baseline', md)
        self.assertIn('- etf: 2 reports', md)

    def test_gates(self):
        calls = []

        def fake_run(cmd, cwd, timeout=0):
            calls.append(cmd)
            if 'verify.py' in cmd[1]:
                return subprocess.CompletedProcess(cmd, 0, 'PASS ust10y_analysis.html', '')
            if 'chart_audit.py' in cmd[1]:
                return subprocess.CompletedProcess(cmd, 0, 'reports 1 | errors 0 | WRONG points >3% vs x: 0 | y', '')
            if 'indicator_audit.py' in cmd[1]:
                bad = 'bad' in cmd[2]
                return subprocess.CompletedProcess(cmd, int(bad), f"{'FAIL' if bad else 'ok  '} {cmd[2]}: 61 points", '')
            return subprocess.CompletedProcess(cmd, 0, '', '')   # node --check
        page = '<section class="tg-d tg-d--price" data-x="1"></section>\n<script>var a = 1;</script>\n'
        with tempfile.TemporaryDirectory() as wt, unittest.mock.patch.object(ar, 'run', fake_run):
            os.makedirs(os.path.join(wt, 'reports', 'fixed'))
            os.makedirs(os.path.join(wt, 'reports', 'etf'))
            os.makedirs(os.path.join(wt, 'reports', 'indicators'))
            for fam in ('fixed', 'etf', 'indicators'):
                with open(os.path.join(wt, 'reports', fam, 'x_analysis.html'), 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write(page)
            ok, why = ar.gates(wt, 'fixed/x', family='fixed')
            self.assertTrue(ok, why)
            self.assertFalse(any('chart_audit.py' in c[1] for c in calls))   # no chart_audit on a bond page
            self.assertIn('node --check ok | delta boxes 1', why)
            self.assertTrue(ar.gates(wt, 'etf/x', family='etf')[0])
            self.assertEqual(calls[-2][1:], ['tools/chart_audit.py', 'etf/x'])
            ok, why = ar.gates(wt, 'indicators/x', family='indicators')
            self.assertTrue(ok, why)
            self.assertEqual(calls[-2][1:], ['tools/indicator_audit.py', 'indicators/x'])
            self.assertIn('indicator_audit ok', why)
            os.replace(os.path.join(wt, 'reports', 'indicators', 'x_analysis.html'),
                       os.path.join(wt, 'reports', 'indicators', 'bad_analysis.html'))
            self.assertFalse(ar.gates(wt, 'indicators/bad', family='indicators')[0])   # a wrong point fails the gate
            with open(os.path.join(wt, 'reports', 'etf', 'x_analysis.html'), 'w', encoding='utf-8', newline='\n') as fh:
                fh.write(page.replace('<section class="tg-d tg-d--price" data-x="1"></section>', ''))
            ok, why = ar.gates(wt, 'etf/x', family='etf')
            self.assertFalse(ok)                                             # no delta box
            self.assertIn('delta boxes 0', why)

    @unittest.skipUnless(__import__("shutil").which("node"), "node is not installed")
    def test_node_check(self):
        self.assertIsNone(ar.node_check('<script src="x.js"></script><script>var a = [1, 2];</script>'))
        self.assertIn('script 0', ar.node_check('<script>var a = ;</script>') or '')

    def test_no_change_skips_the_checker(self):
        agents = []

        def fake_claude(agent, prompt, wt, log, model=None):
            agents.append(agent)
            return {'result': 'NO CHANGE: no newer close', 'total_cost_usd': 0.5}
        i = {s['slug']: s for s in self.items()}['etf/voo']
        with unittest.mock.patch.object(ar, 'claude', fake_claude), unittest.mock.patch.object(ar, 'git', lambda *a: ''):
            out = ar.refresh_one(i, 'C:/wt', 'C:/logs', __import__('threading').Lock())
        self.assertEqual((out['verdict'], agents), ('unchanged', ['ttg-report-builder']))

    def test_run_lock(self):
        with tempfile.TemporaryDirectory() as d:
            with ar.run_lock(d, wait_s=0):
                with self.assertRaisesRegex(RuntimeError, 'still holds'):
                    with ar.run_lock(d, wait_s=0, poll_s=0):
                        pass
            with ar.run_lock(d, wait_s=0):   # released when the first run ends
                pass


class MergeBase(unittest.TestCase):
    """A conflict only in generated data/ is healed by regenerating; any other conflict aborts cleanly (7-8 Oct 2026)."""
    def repo(self, d, path, ours, theirs):
        import subprocess
        g = lambda *a: subprocess.run(['git', *a], cwd=d, capture_output=True, text=True, check=True)
        g('init', '-q', '-b', 'main'); g('config', 'user.email', 't@t'); g('config', 'user.name', 't')
        os.makedirs(os.path.join(d, 'tools'), exist_ok=True)
        for tool in ('manifest.py', 'style_tags.py', 'card_tags.py', 'seo.py'):   # stand-ins for the real generators
            open(os.path.join(d, 'tools', tool), 'w').write('pass\n')
        os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
        open(os.path.join(d, path), 'w').write('base\n'); g('add', '-A'); g('commit', '-q', '-m', 'base')
        g('checkout', '-q', '-b', 'review'); open(os.path.join(d, path), 'w').write(ours + '\n'); g('commit', '-qam', 'ours')
        g('checkout', '-q', 'main'); open(os.path.join(d, path), 'w').write(theirs + '\n'); g('commit', '-qam', 'theirs')
        g('checkout', '-q', 'review')
        return g

    def test_a_crashed_runs_pages_are_cleared_but_other_work_stops_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.repo(d, 'reports/x_analysis.html', 'ours', 'theirs')
            page, tool = os.path.join(d, 'reports', 'x_analysis.html'), os.path.join(d, 'tools', 'manifest.py')
            ar.clear_crashed_run(d)                            # a clean worktree: nothing to do
            open(page, 'w').write('half a refresh\n')
            with contextlib.redirect_stdout(io.StringIO()) as out:
                ar.clear_crashed_run(d)
            self.assertIn('reports/x_analysis.html', out.getvalue())
            self.assertEqual(open(page).read(), 'ours\n')
            self.assertEqual(g('status', '--porcelain').stdout, '')
            open(page, 'w').write('half a refresh\n'); open(tool, 'w').write('someone is working\n')
            with self.assertRaises(RuntimeError):
                ar.clear_crashed_run(d)
            self.assertEqual(open(page).read(), 'half a refresh\n')   # nothing is dropped when the run stops

    def test_generated_data_conflict_is_healed(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.repo(d, 'data/card_tags.json', 'ours', 'theirs')
            ar.merge_base(d, 'main')
            self.assertEqual(open(os.path.join(d, 'data', 'card_tags.json')).read(), 'theirs\n')
            self.assertEqual(g('status', '--porcelain').stdout, '')
            self.assertIn('healed by regenerating', g('log', '-1', '--format=%s').stdout)

    def test_an_open_alert_heads_the_morning_list(self):
        import datetime
        import refresh_queue as rq
        md = rq.today_md([], datetime.date(2026, 10, 8), '2026-10-08T18:30', '2026-10-08T06:30 auto_refresh failed: boom\n')
        self.assertIn('**ALERT', md.splitlines()[2])
        self.assertIn('boom', md)
        self.assertNotIn('ALERT', rq.today_md([], datetime.date(2026, 10, 8), 'x'))

    def test_other_conflicts_abort_and_raise(self):
        with tempfile.TemporaryDirectory() as d:
            g = self.repo(d, 'reports/x_analysis.html', 'ours', 'theirs')
            with self.assertRaisesRegex(RuntimeError, 'merge aborted'):
                ar.merge_base(d, 'main')
            self.assertEqual(g('status', '--porcelain').stdout, '')   # not left half-merged
            self.assertEqual(open(os.path.join(d, 'reports', 'x_analysis.html')).read(), 'ours\n')


class Publish(unittest.TestCase):
    """The review branch goes live only after the checks pass, as a fast-forward, never forced (Oki, 29 Oct 2026)."""
    def setup(self, d, main_edit=None):
        import subprocess
        g = lambda cwd, *a: subprocess.run(['git', *a], cwd=cwd, capture_output=True, text=True, check=True).stdout
        origin, wt, other = (os.path.join(d, n) for n in ('origin.git', 'wt', 'other'))
        g(d, 'init', '-q', '--bare', '-b', 'main', origin)
        g(d, 'clone', '-q', origin, wt)
        g(wt, 'config', 'user.email', 't@t'); g(wt, 'config', 'user.name', 't')
        os.makedirs(os.path.join(wt, 'tools'))
        open(os.path.join(wt, 'tools', 'run_checks.py'), 'w').write('pass\n')   # stand-in: the checks pass
        open(os.path.join(wt, 'reports.txt'), 'w').write('base\n')
        g(wt, 'add', '-A'); g(wt, 'commit', '-q', '-m', 'base'); g(wt, 'push', '-q', 'origin', 'main')
        g(wt, 'checkout', '-q', '-b', ar.BRANCH)
        open(os.path.join(wt, 'reports.txt'), 'w').write('refreshed\n'); g(wt, 'commit', '-qam', 'refresh')
        if main_edit:   # someone pushes to main while the run works
            g(d, 'clone', '-q', origin, other)
            g(other, 'config', 'user.email', 't@t'); g(other, 'config', 'user.name', 't')
            path, text = main_edit
            open(os.path.join(other, path), 'w').write(text); g(other, 'add', '-A'); g(other, 'commit', '-qm', 'main moved')
            g(other, 'push', '-q', 'origin', 'main')
        main_tip = lambda: g(origin, 'rev-parse', 'main').strip()
        return wt, main_tip, lambda: g(wt, 'rev-parse', 'HEAD').strip()

    def test_fast_forward(self):
        with tempfile.TemporaryDirectory() as d:
            wt, main_tip, head = self.setup(d)
            self.assertTrue(ar.publish(wt, True).startswith('live'))
            self.assertEqual(main_tip(), head())

    def test_failed_checks_never_publish(self):
        with tempfile.TemporaryDirectory() as d:
            wt, main_tip, head = self.setup(d)
            before = main_tip()
            self.assertIn('run_checks failed', ar.publish(wt, False))
            self.assertEqual(main_tip(), before)

    def test_main_moved_is_merged_then_published(self):
        with tempfile.TemporaryDirectory() as d:
            wt, main_tip, head = self.setup(d, ('notes.txt', 'new page\n'))
            self.assertTrue(ar.publish(wt, True).startswith('live'))
            self.assertEqual(main_tip(), head())
            self.assertEqual(open(os.path.join(wt, 'notes.txt')).read(), 'new page\n')   # main's commit kept

    def test_a_real_conflict_leaves_main_alone(self):
        with tempfile.TemporaryDirectory() as d:
            wt, main_tip, head = self.setup(d, ('reports.txt', 'hand fix\n'))
            before = main_tip()
            self.assertIn('not published', ar.publish(wt, True))
            self.assertEqual(main_tip(), before)


if __name__ == '__main__':
    unittest.main()
