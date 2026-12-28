# Builder brief — one TTG stock report

**Before anything else, read `claude/PITFALL_RULES.md`** — the prevention rule for every error class earlier runs made (the full log with examples is `claude/REPORT_PITFALLS.md`; open it only to look up an example). Treat every rule there as part of this brief.

REPO: C:\Users\jon_o\Desktop\Coding projects\thetiltedgent.com (Windows, Git Bash). Write exactly ONE file: reports/<slug>_analysis.html (slug = lowercase ticker, dots removed). Touch nothing else in the repo. Do NOT git add/commit/push — the orchestrator verifies and publishes. Temp files go ONLY in a per-ticker folder $TEMP/ttg_<slug>/ (other builders run in parallel and share $TEMP — never use generic names).

## Step 0 — identity
Confirm on a fetched page what company trades under the ticker, where it came from (renames, mergers, spin-offs), and that it is a current S&P 500 constituent. Tickers get recycled: digrin's "P" page is old Pandora, not Everpure. If it is not in the S&P 500 or identity is unclear, STOP, write nothing, report why.

## Template
Accent colour: never red or red-orange (it clashes with the site's loss/bear red); pick a colour distinct from green/red/amber/blue/purple chart lines.
Copy structure, CSS, section order and chart script of reports/ctsh_analysis.html exactly (read the whole file). House style: Playfair headings; one distinct per-company --accent (also used in the chart gradient rgba). Sections in CTSH order: amber "⚠ Static data as of <Month D, YYYY> (...)" banner, hero, 01 Company Overview, 02 Core Businesses (seg-bar + biz-cards), 03 Moat & Vulnerabilities, 04 Key Financial Metrics, 05 Analyst Consensus, 06 Catalysts, 5-year price + RSI charts, bull/bear, risks, disclaimer.
Headings are real elements: the company name is `<h1 class="company-name" …>` (exactly one h1 per page; verify.py fails the page otherwise), each numbered section title and the commentary title is `<h2 class="section-title">`, and sub-headings inside a section are h3 (card headings keep the h4 their CSS styles). Never a `<div>` for any of them.
Adapt metrics to the model: banks — NIM/ROTCE/CET1/efficiency, gross margin & current ratio n/m; REITs — lead with FFO/AFFO; insurers — combined ratio (not brokers); utilities — rate base, allowed ROE.
REQUIRED vs CTSH: wrap the metrics table as `<div class="fin-scroll"><table class="fin-table">…</table></div>` and add right after the .fin-table CSS rules:
.fin-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.fin-scroll > .fin-table { min-width: 760px; }
The metrics table must have a row whose label cell is exactly `EPS (TTM)` (tooltip span allowed) and a `Trailing P/E` row. Never include the string "tg-sitenav". LF line endings, UTF-8.

## Depth — every new build is T1 (Oki, 5 Oct 2026)
An initial build covers everything a T1 refresh would (`claude/briefs/REFRESH.md`, TASK B): the latest reported quarter or half, with results vs consensus where a primary source gives it; management's own words from the latest call or presentation (verbatim only from a fetched transcript or release); current guidance; analyst rating and target changes since that print (dated, from the firm or a ratings table); and material company news up to the banner date. No delta box on a new build. Before writing 01 and 06, read the company's own releases from the last print up to the banner date: approvals, pricing or regulatory agreements, list designations and deals that land between results are part of the picture (6 Oct 2026 batch).

## Non-US listings (6 Oct 2026)
For a company whose report uses its home-market listing (no S&P 500 requirement; identity check still applies):
- Slug: a short lowercase name (≤ 8 letters, e.g. `tencent`, `dtelekom`) when the ticker is numeric or clashes with a library slug; otherwise the ticker. Add the slug → Yahoo symbol pair to `YAHOO_SYMBOL` in `tools/chart_audit.py` before the build.
- `<title>` = `<EXCHANGE SYMBOL> — <Company name> | Stock Analysis`, the symbol exactly as Yahoo lists it (`0700.HK`, `DTE.DE`, `ATCO-A.ST`). No pseudo-tickers. `tools/seo.py` (run by the orchestrator after you) owns three things: the `, <Mon YYYY> | The Tilted Gent` ending of the `<title>`, the `<!-- tg-seo -->` head block and the `<!-- tg-return -->` bar after `<body>`. Leave them as you find them; never write them yourself.
- Price, chart and per-share figures in the listing's currency, with its marker (€, HK$, ¥, ₩, £/p, CHF …); the hero says which. `Mkt Cap:` in USD at the banner-date FX close (source named), local figure beside it.
- Banner date = the latest settled home-market close on or before the batch date (holidays move it earlier; say which).
- Metrics columns: Industry Avg plus the S&P 500, written by `tools/index_stats.py` like every report (Oki, 9 Oct 2026); never a home-index column. Home-index returns (DAX, Nikkei 225, Hang Seng …) go in the Context column with their levels and source. Short interest only where the market publishes it.
- Primary sources: the exchange's filing system (HKEXnews, DART, MOPS, TDnet/EDINET, CNMV …) and the company's IR site, English versions where they exist.
- Global listings (in neither the S&P 500 nor the Nasdaq-100): the hero rank row carries home-market ranks/constituencies dated to the banner date from a fetched source; re-check each at every refresh, and drop any you cannot source as of the banner date (Oki, 8 Oct 2026).
- Long unbroken strings (source URLs, "US$488.1B (HK$3.83T)") overflow 390 px: keep `.container * { overflow-wrap: anywhere; }` in the page CSS.

## Data rules (hard — a plausible fabrication is the worst outcome)
- Price: the most recent settled close — a stockanalysis.com/stocks/<t>/history/ row that HAS an Adj. Close value. (WebFetch needs a domain surfaced by a WebSearch first; one search per new domain.) Header .price-current == LAST value of `prices` to the cent. Banner date = that close's date.
- Chart: ~60 MONTHLY closes: `const labels = [...]`, `const prices = [...]`, equal lengths, last point = the settled close. digrin.com/stocks/detail/<T>/price "Real price" column is the usual source (ignore its header price); cross-check the last two month-ends against stockanalysis daily rows. Yahoo finance.yahoo.com/quote/<T>/history/?frequency=1mo is the fallback. Never daily or <5y data under a 5-year heading; if <5y of history exists, say so in the heading/note.
- Every number from a fetched page. A metric that doesn't exist, doesn't apply or can't be sourced → "—" in its cell, never "n/v" or "not sourced" on the page. A competitor bubble missing 2 or more of its 3 figures → swap in a competitor that reports them, or drop the bubble (Oki, 29 Oct 2026). Estimates labelled. Trailing P/E == price ÷ TTM EPS (check arithmetic): compute it from the page's own price and EPS cells, never copy a data site's P/E field, which divides by unrounded EPS (10 reports were off on 26 Sep 2026). 52-week range must contain the price. If you recompute market cap etc. at your price, say so.
- Named analyst calls, executives and quotes ONLY if seen on a fetched page.
- Voice, reader and gambling-company rules: CLAUDE.md (Voice, Reader, Gambling operators). Keep the disclaimer.
- Check history (splits, spin-offs, mergers, bankruptcies) before trusting long-run per-share series.

## Verify
`py -3 tools/chart_audit.py <slug>` must report 0 wrong points (every chart point within 3% of Yahoo's month-end close, or of its dividend-adjusted close if the chart says it is dividend-adjusted). Chart plain closes, not dividend-adjusted ones: a named slug whose series is dividend-adjusted without saying so fails the audit (Oki, 8 Oct 2026).
`py -3 tools/verify.py reports/<slug>_analysis.html` must print PASS and its pe=stated/calc pair must agree (±0.1). Extract the <script> body to $TEMP and `node --check` it. Fix until clean.
`py -3 tools/index_rank.py <slug>` once the page and its index card exist: it writes the header's "Mkt Cap Ranking" row (S&P 500 / Nasdaq-100 rank on the banner date). It writes member pages only; a global listing's row and fine print are left alone (see Non-US listings). On a member page ranks are tool-written, never typed: no Global/US/exchange rank pills, no companiesmarketcap.com ranks (Oki, 8 Oct 2026).
`py -3 tools/index_stats.py <slug>` after that: it writes Section 04's S&P 500 / Nasdaq-100 column (header, every cell, from the members' own reports) and its methods sentence in the fine print. Leave that column's cells "—" when you build and never describe it as estimated or SPY/QQQ-sourced; fix by hand any sentence the tool prints as LEFT (Oki, 8 Oct 2026).

## Return (short, no file contents)
1 verify line + chart_audit line · 2 index-card company name · 3 sector key (communicationservices consumerdiscretionary consumerstaples energy financials healthcare industrials materials realestate technology utilities) · 4 industry label in index style — reuse one of the existing labels in reports/index.html's #find options when one fits · 5 S&P 500 add date YYYY-MM-DD + source · 6 Nasdaq-100 member now? · 7 price, date, source URLs · 8 anything unsourced or doubtful (brief) · 9 `PITFALLS:` any error class from REPORT_PITFALLS.md you caught yourself mid-build (letter + one-line example) — this feeds the log.

PRIVACY: never put the user's email, name or any personal data in any request (headers, user-agents, query strings). Read sec.gov with WebFetch; never add a contact user-agent yourself. If WebFetch can't read a page, use another source.

## Lessons from the last checker round (hard rules)
- Nothing dated AFTER the banner date may appear (analyst calls, news, "52-week change", RSI, peer quotes). stockanalysis/companiesmarketcap live fields during the next session are intraday — recompute at the banner-date close or omit.
- Peer market caps: price at the banner-date close × shares outstanding, labelled as our calculation.
- Quotes must be verbatim from a fetched page; otherwise paraphrase and attribute.
- Analyst calls: firm, analyst, rating, prior→new target and date must all be on a fetched page; drop what isn't.
- Search-result snippets and AI "summaries" are not sources. Label them ("as summarised by …") or leave the claim out.
- Never write a count or superlative ("five straight years", "only cut", "same week") without checking it against your own data.
- Short interest always carries its settlement date ("at the Sep 15 settlement"), never the date you read it.
- Figures from financial statements (capex, cash flow, segments, debt) come from the filing's raw text, not a WebFetch summary; summaries returned wrong capex twice on one report (30 Sep 2026).
- 29 Oct 2026 retro (unattended refreshes): data-site quarterly/TTM figures yield to the company's release (TSM, PM, GL, WAB); a forward P/E names its EPS year and is called NTM only when the source does (MSCI, COF, SPOT); never write "polled by S&P Global" (or LSEG, FactSet) unless the fetched page names the poll (FITB NDAQ SPOT CBRE); index membership from the provider's list, not a Wikipedia table (ATCO-A.ST, SAF.PA); holders and stakes from 13F/13G/13D or the proxy, dated; the dividend-yield Context cell holds `dividend ÷ header price` and no other `$x ÷ $y` (the data layer's post-pass reads the first one).
