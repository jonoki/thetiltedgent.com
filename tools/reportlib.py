"""How a published report page is read: its text and numbers, what the page says, and whether it is sound.
Imported by the scripts in tools/; not run on its own. Where the files are (the repo, report paths, the index
cards and the manifest's data files) is tools/repodata.py.

Everything that reads a report page reads it through here, so a change to the report markup (a new
title format, a renamed price class) is made once rather than in four scripts that drift apart.
"""
import html as htmllib
import os
import re
import time
from typing import Final, TypedDict


# The header price must equal the chart's last point, to the cent: the rule every build and refresh is held to.
PRICE_EXACT = 0.006
REPLACE_TRIES = 10   # write_text: attempts at the final replace, 0.2 s apart
# A looser reconciliation for the manifest: chart series are often rounded (1 dp, or whole dollars on a
# four-figure price), so a stored series is only flagged when it misses by more than 5 cents and 0.1%.
PRICE_ROUNDED_ABS, PRICE_ROUNDED_REL = 0.05, 0.001

FULL_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June',
               'July', 'August', 'September', 'October', 'November', 'December']
MON3 = [m[:3] for m in FULL_MONTHS]                                    # 'Jan' ... 'Dec'
MON = {m.lower(): i + 1 for i, m in enumerate(MON3)}                  # 'jan' -> 1, for lower-cased input
MONTHS = {m: i + 1 for i, m in enumerate(FULL_MONTHS)}
MONTHS.update({m: i + 1 for i, m in enumerate(MON3)})   # 'Aug 12, 2026'
MONTHS['Sept'] = 9

_DASHES = str.maketrans({'\u2212': '-', '\u2013': '-', '\u2014': '-'})   # minus sign, en dash, em dash


# ---------- text and numbers ----------


def read_text(path: str) -> str:
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def write_text(path: str, text: str) -> None:
    """Write text as UTF-8 with LF line endings (the repo's rule), creating the folder if needed. Atomic: the text
    goes to a temp file beside the target, which then replaces it, so a reader (or a run killed mid-write) never
    sees half a file. Windows refuses the replace while another process has the target open; that is retried
    for up to about 2 s."""
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(text)
        for attempt in range(REPLACE_TRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == REPLACE_TRIES - 1:
                    raise
                time.sleep(0.2)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def normalize_dashes(s: str) -> str:
    """Minus sign, en dash and em dash -> '-', so a number typed with any of them reads as negative."""
    return s.translate(_DASHES)


def strip_tags(s: str) -> str:
    """Markup removed and entities decoded: the text a reader sees in a cell or span."""
    return htmllib.unescape(re.sub(r'<[^>]+>', '', s)).strip()


def to_number(s: str) -> float | None:
    """A whole string read as one number: '1,234.5', '$12.30', '4.1%', '−3.2' -> float; anything else -> None."""
    s = normalize_dashes(s.replace(',', '').replace('$', '').replace('%', '').strip())
    try:
        return float(s)
    except ValueError:
        return None


def first_number(s: str | int | float | None) -> float | None:
    """The first number in a text cell: '12.4x (vs 18x)' -> 12.4. None for n/m, n/a or no number.
    Brackets or a leading minus make it negative: '($1.2B)' -> -1.2. Numbers pass through as floats."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = normalize_dashes(s)
    if re.search(r'\bn/?m\b|\bn/?a\b|not meaningful', s, re.I):
        return None
    m = re.search(r'(\(?)(-?)\$?\s*(\d[\d,]*\.?\d*)', s)
    if not m:
        return None
    v = float(m.group(3).replace(',', ''))
    return -v if (m.group(1) or m.group(2)) else v


def iso_date(text: str | None) -> str | None:
    """'September 10, 2026' -> '2026-09-10'; None when it is not a date in that form."""
    if not text:
        return None
    m = re.match(r'([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})', text.strip())
    if not m or m.group(1) not in MONTHS:
        return None
    return f'{int(m.group(3)):04d}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}'


# ---------- what a report page says ----------

def as_of(t: str) -> tuple[str | None, bool]:
    """(the report's as-of date as YYYY-MM-DD or None, whether the page gave a range). The first "as of"
    statement wins; a range ('August 19–20, 2026') gives its first day."""
    day = r'(?:the\s+)?(?:[A-Za-z]+day,?\s+)?'
    single = (re.search(r'Static data as of ' + day + r'([A-Za-z]+ \d+, \d{4})', t)
              or re.search(r'Data as of ' + day + r'([A-Za-z]+ \d+, \d{4})', t)
              or re.search(r'as of ' + day + r'([A-Za-z]+ \d+, \d{4})\s*(?:close|market close|\(market close\))', t))
    if single:
        return iso_date(single.group(1)), False
    span = re.search(r'Static data as of ([A-Za-z]+ \d+)[–\-—]\d+, (\d{4})', t)
    if span:
        return iso_date(f'{span.group(1)}, {span.group(2)}'), True
    return None, False


def parse_title(t: str) -> tuple[str | None, str | None]:
    """(ticker, name) from the <title>: 'AAPL — Apple Inc. | Stock Analysis' or 'Apple Inc. (AAPL) — …'.
    Either part is None when the title is in neither form."""
    m = re.search(r'<title>\s*([A-Z0-9][A-Z0-9.\-]*)\s*[\u2014\u2013\-]\s*(.*?)\s*(?:\|[^<]*)?</title>', t, re.S)
    if m:
        return m.group(1), htmllib.unescape(m.group(2))
    m = re.search(r'<title>\s*(.*?)\s*\(([A-Z][A-Z0-9.\-]*)\)\s*[\u2014\u2013\-]\s*.*?</title>', t, re.S)
    if m:
        return m.group(2), htmllib.unescape(m.group(1))
    return None, None


# A currency marker before a number: $, HK$/A$/S$/R$/C$/NT$, €, £, ¥, ₩, ₹, or a 3-letter code (non-US reports).
CUR = r'(?:[A-Z]{0,2}\$|[€£¥₩₹]|(?:CHF|SEK|SAR|INR|EUR|JPY|KRW|TWD|CNY|HKD|GBP|GBp|GBX|AUD|SGD|USD|CAD)\s?)?'


def bare_ticker(t: str) -> str:
    """A ticker without its exchange suffix, spaces, dots or hyphens: '6501.T' and '6501', 'ATCO-A.ST' and 'ATCO A'
    compare equal."""
    return re.sub(r'[\s.\-]', '', re.sub(r'\.[A-Z]{1,2}$', '', t.strip().upper()))


def header_price(t: str) -> float | None:
    """The price in the report header (currency marker and commas removed), or None."""
    m = (re.search(r'class="price-current"[^>]*>\s*' + CUR + r'([\d,]+\.\d+)', t)
         or re.search(r'class="price[ "][^>]*>\s*' + CUR + r'([\d,]+\.\d+)', t)
         or re.search(r'class="price-now[ "][^>]*>\s*' + CUR + r'([\d,]+\.\d+)', t))
    return to_number(m.group(1)) if m else None


# A US-dollar amount with its scale: '$41.89B', 'US$79.69B', '~$4.50 Trillion', '$950M'. The '$' must be bare or 'US$':
# HK$, NT$, A$, S$, R$ (a letter before the '$') are local currencies, which a non-US report prints after the USD figure.
_USD_CAP = re.compile(r'(?:\bUS|(?<![A-Za-z]))\$\s*(\d[\d,]*(?:\.\d+)?)\s*(Trillion|Billion|Million|T|B|M)\b')
_SCALE = {'T': 1e12, 'Trillion': 1e12, 'B': 1e9, 'Billion': 1e9, 'M': 1e6, 'Million': 1e6}


def usd_cap(s: str | None) -> float | None:
    """A market-cap text's first US-dollar amount, in dollars: '$1.2T' -> 1.2e12, 'US$488.1B (HK$3.83T)' -> 4.881e11,
    '$950M' -> 9.5e8. None when the text is missing or has no dollar amount with a T/B/M scale ('HK$673B' alone)."""
    m = _USD_CAP.search(s or '')
    return float(round(float(m.group(1).replace(',', '')) * _SCALE[m.group(2)])) if m else None


def header_mcap(t: str) -> tuple[str, float] | None:
    """The header's 'Mkt Cap: ~$33.7B' as (text, dollars): the first text after the label, past any tags that wrap it
    (a tooltip span on the non-US reports), read by usd_cap. Global listings print US dollars first (BUILD.md "Non-US
    listings")."""
    m = re.search(r'Mkt Cap:(?:\s*</[^>]+>)?\s*(?:<[^>]+>\s*)*([^<]+)', t)
    if not m:
        return None
    dollars = usd_cap(m.group(1))
    return (m.group(1).strip(), dollars) if dollars is not None else None


_NUM = r'[−\-+]?\d[\d,]*(?:\.\d+)?'   # a signed number as printed: '−0.2', '+142', '3.88', '1,234'


def header_value(t: str) -> float | None:
    """An economic indicator's header value: the .price-current's data-value attribute when it has one (a range such
    as the Fed's target range prints both ends, and data-value names the one the chart plots), else the first number
    in it with its sign ('3.88%', '−0.2 pp', '+142K' -> 142). None when there is no .price-current or no number."""
    m = re.search(r'<div\b([^>]*\bclass="price-current\b[^"]*"[^>]*)>(.*?)</div>', t, re.S)
    if not m:
        return None
    dv = re.search(r'\bdata-value="([^"]*)"', m.group(1))
    if dv:
        return to_number(dv.group(1))
    n = re.search(_NUM, strip_tags(m.group(2)))
    return to_number(n.group(0)) if n else None


_RANGE = re.compile(r'(' + _NUM + r')[^\d\s–—]*\s*(?:–|—|\s-\s|\sto\s)\s*(' + _NUM + ')')


def indicator_range(t: str) -> list[float] | None:
    """[low, high] from the first table row labelled '52-Week Range' or '12-Month Range' (an indicator's Key Figures
    table): the two numbers either side of an en/em dash, a spaced hyphen or 'to', signs kept ('−13K – 254K')."""
    cell = row_value(table_rows(t), r'(?:52-Week|12-Month) Range\b', re.I)
    m = _RANGE.search(cell) if cell else None
    if not m:
        return None
    lo, hi = to_number(m.group(1)), to_number(m.group(2))
    return [lo, hi] if lo is not None and hi is not None else None


TABLE_ROW = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S)
_CELL = re.compile(r'<(t[dh])[^>]*>(.*?)</t[dh]>', re.S)


def table_rows(t: str) -> list[tuple[str, str]]:
    """(label, value) text of every table row in t whose second cell is a <td>, in page order. The label is
    the first cell (<td> or <th>); header rows (all <th>) are skipped. Cells are read with tags stripped,
    because metrics labels are often split into tooltip spans ("<span>EPS</span> (<span>TTM</span>)"), and
    whitespace is collapsed. The one reader of report tables: manifest.py, verify.py and style_tags.py use it."""
    rows = []
    for row in TABLE_ROW.findall(t):
        cells = _CELL.findall(row)
        if len(cells) >= 2 and cells[1][0] == 'td':
            label, value = (re.sub(r'\s+', ' ', strip_tags(body)) for _, body in cells[:2])
            rows.append((label, value))
    return rows


# The .fin-table rows the style tags use, by the key the manifest stores them under: label patterns, case-insensitive.
FIN_TABLE_ROWS = {'pe_trailing': r'^(Trailing P/E|P/E\b)', 'revenue_growth': r'^Revenue Growth', 'roic': r'^ROIC',
                  'debt_to_equity': r'^Debt[- ]to[- ]Equity', 'beta': r'^Beta'}


def fin_table(t: str) -> dict[str, str]:
    """The FIN_TABLE_ROWS cells as text, the first match for each, from every table of class fin-table (a page may
    carry a segment table before the metrics table), or from the whole page when it has none (HD, UNH)."""
    tables = re.findall(r'<table class="fin-table"[^>]*>.*?</table>', t, re.S)
    rows = table_rows(''.join(tables) if tables else t)
    found = {key: row_value(rows, label, re.I) for key, label in FIN_TABLE_ROWS.items()}
    return {key: value for key, value in found.items() if value is not None}


def row_value(rows: list[tuple[str, str]], label: str, flags: int = 0) -> str | None:
    """The value of the first row whose label matches the regex label (re.match), else None."""
    return next((value for lab, value in rows if re.match(label, lab, flags)), None)


def _js_arrays(t: str, name: str) -> list[str]:
    """The body of every `const|let|var <name> = [...]` in the page's scripts."""
    return [m.group(1) for m in re.finditer(r'(?:const|let|var)\s+' + name + r'\s*=\s*\[(.*?)\]\s*;', t, re.S)]


def _labels(body: str) -> list[str]:
    """Quoted strings in an array body, unescaped; allows 'Sep \\'21', "Oct '21" and `Nov 21`."""
    out = []
    for dq, sq, bq in re.findall(r'"((?:\\.|[^"\\])*)"|\'((?:\\.|[^\'\\])*)\'|`([^`]*)`', body):
        out.append((dq or sq or bq).replace("\\'", "'").replace('\\"', '"'))
    return out


def _numbers(body: str) -> list[float]:
    """Numbers in an array body, split on commas (a character class containing ',' would swallow a
    whole array written without spaces as one token). Entries that are not numbers are dropped."""
    vals = (to_number(part.strip()) for part in body.split(',') if part.strip())
    return [v for v in vals if v is not None]


def chart_series(t: str) -> tuple[list[str], list[float]] | tuple[None, None]:
    """(labels, prices) of the main price chart, or (None, None) when the page defines no arrays.
    A page may define more than one series; the main one is the first labels/prices pair of equal length,
    else the first of each."""
    label_arrays = [_labels(b) for b in _js_arrays(t, 'labels')]
    price_arrays = [_numbers(b) for b in _js_arrays(t, 'prices')]
    if not label_arrays or not price_arrays:
        return None, None
    return next(((la, pa) for la in label_arrays for pa in price_arrays if len(la) == len(pa)),
                (label_arrays[0], price_arrays[0]))


_DASH = r'(?:&ndash;|&mdash;|&#8211;|&#x2013;|[\u2013\-\u2014])'


def range_52w(t: str) -> list[float] | None:
    """[low, high] from the metrics-table 52-week row (else the first '52-week range $x – $y' in the page)."""
    m = (re.search(r'52-Week Range[^<]*</t[dh]>\s*<td[^>]*>\s*' + CUR + r'([\d,]+\.\d+)\s*' + _DASH + r'\s*' + CUR + r'([\d,]+\.\d+)', t, re.S)
         or re.search(r'52[- ]Week Range.{0,120}?\$([\d,]+\.\d+)\s*' + _DASH + r'\s*\$([\d,]+\.\d+)', t, re.S))
    return [float(g.replace(',', '')) for g in m.groups()] if m else None   # both groups are plain numbers


class StructureCounts(TypedDict):
    """How many of each skeleton element a page has (structure_counts)."""
    doctype: int
    html: int
    head: int
    head_close: int
    body: int
    body_close: int
    html_close: int
    style_open: int
    style_close: int
    style_in_comment: int
    canvas: int
    lines: int
    sitenav: int
    h1: int


_NOT_MARKUP = re.compile(r'<!--.*?-->|<(script|style)\b.*?</\1>', re.S)


def structure_counts(t: str) -> StructureCounts:
    """How many of each skeleton element the page has; a sound page has exactly one of each tag pair."""
    return {
        'doctype': t.count('<!DOCTYPE'),
        'html': len(re.findall(r'<html[\s>]', t)),
        'head': len(re.findall(r'<head[\s>]', t)),
        'head_close': t.count('</head>'),
        'body': len(re.findall(r'<body[\s>]', t)),
        'body_close': t.count('</body>'),
        'html_close': t.count('</html>'),
        'style_open': len(re.findall(r'<style[\s>]', t)),
        'style_close': t.count('</style>'),
        # a style tag written inside a CSS comment still ends the style element, but balances the two counts above
        'style_in_comment': len(re.findall(r'/\*(?:(?!\*/).)*?</?style', t, re.S)),
        'canvas': t.count('<canvas'),
        'lines': t.count('\n'),
        'sitenav': t.count('tg-sitenav'),
        # real headings only: not one in a comment, a script or a style
        'h1': len(re.findall(r'<h1[\s>]', _NOT_MARKUP.sub('', t))),
    }


SKELETON: Final = ('doctype', 'html', 'head', 'head_close', 'body', 'body_close', 'html_close')


def family_of(path: str) -> str | None:
    """The family folder of a report under reports/<family>/ ('etf', 'indicators'), else None (a stock report)."""
    folder = os.path.dirname(os.path.abspath(path))
    return os.path.basename(folder) if os.path.basename(os.path.dirname(folder)) == 'reports' else None


def expected_canvases(path: str) -> tuple[int, ...]:
    """The canvas counts a sound page may have: the price chart and one other; bond and cash reports
    (reports/fixed/) add the yield curve; an economic indicator (reports/indicators/) has its history chart and one
    or two others (SOFR, EFFR and CORRA, built as bond pages, keep their curve chart)."""
    return {'fixed': (3,), 'indicators': (2, 3)}.get(family_of(path) or '', (2,))


def structure_problems(counts: StructureCounts, path: str) -> list[str]:
    """What is wrong with a page's skeleton, as manifest warning codes; empty for a sound page. The one
    definition of a sound report: verify.py gates on it and manifest.py records it. A missing </head> (EXPD)
    or </style> (CAT, blank for five weeks) is caught here, and so is a style tag inside a CSS comment (the
    delta-box CSS header, 30 Sep 2026), which ends the style element early and shows the rest of the CSS as text.
    A page has exactly one <h1>, the company or fund name (678 reports had none until 28 Dec 2026)."""
    problems = []
    if not all(counts[k] == 1 for k in SKELETON):
        problems.append('document_skeleton_incomplete')
    if counts['style_open'] != counts['style_close']:
        problems.append('style_unbalanced')
    if counts['style_in_comment']:
        problems.append('style_tag_in_css_comment')
    if counts['canvas'] not in expected_canvases(path):
        problems.append(f"canvas_count:{counts['canvas']}")
    if counts['sitenav']:
        problems.append('has_legacy_sitenav')
    if counts['h1'] != 1:
        problems.append(f"h1_count:{counts['h1']}")
    return problems


class Metric(TypedDict):
    """One metrics-table row: the cell's text and, when the whole cell is one number, that number."""
    text: str
    number: float | None
