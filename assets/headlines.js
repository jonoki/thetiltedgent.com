// Leave the original section links in place when a story expires or a feed is unavailable.
(() => {
  'use strict';
  const brief = 'https://jonoki.github.io/ttg-brief/brief.json';
  const day = 86400000;
  const dateLabel = new Intl.DateTimeFormat('en-US', {month:'short', day:'numeric', timeZone:'UTC'});
  const eastern = new Intl.DateTimeFormat('sv-SE', {timeZone:'America/New_York'});
  const outlets = {
    'cnbc.com':'CNBC', 'reuters.com':'Reuters', 'marketwatch.com':'MarketWatch',
    'finance.yahoo.com':'Yahoo Finance', 'wsj.com':'WSJ', 'ft.com':'Financial Times',
    'bloomberg.com':'Bloomberg'
  };
  const slots = ['market-story','gambling-story'].map(id => document.getElementById(id));
  const defaults = slots.map(a => a.cloneNode(true));
  let saved = {}, market;

  function articleUrl(value) {
    try {
      const url = new URL(value);
      if (url.protocol === 'https:' && !url.username && !url.password && !url.port) return url;
    } catch { /* missing or invalid link */ }
  }

  function recent(story, days) {
    if (!story || !articleUrl(story.url) || !story.source || !story.title ||
        !/^\d{4}-\d{2}-\d{2}$/.test(story.date)) return false;
    const age = Date.parse(eastern.format(new Date())) - Date.parse(story.date);
    return age >= 0 && age < days * day;
  }

  function topMarket(items) {
    if (!Array.isArray(items)) return;
    for (const item of items.slice().sort((a,b) => (b?.score || 0) - (a?.score || 0))) {
      const url = articleUrl(item?.link);
      const stamp = Date.parse(item?.published_utc);
      if (!url || !Number.isFinite(stamp) || stamp > Date.now() || typeof item.title !== 'string') continue;
      let title = item.title.trim();
      const host = url.hostname.replace(/^www\./,'');
      let source = Object.hasOwn(outlets, host) ? outlets[host] : '';
      if (host === 'news.google.com' && url.pathname.startsWith('/rss/articles/')) {
        const match = title.match(/^(.+) - ([^-]{2,30})$/);
        if (match) { title = match[1]; source = match[2]; }
      }
      if (!source || !title || title.length > 125 ||
          /casino|sportsbook|gaming|gambling|betting|wager|poker|draftkings|fanduel|bet365|sponsored|promo code/i.test(title + ' ' + source)) continue;
      const story = {title, source, url:url.href, date:eastern.format(stamp)};
      if (recent(story, 4)) return story;
    }
  }

  function render() {
    const pick = recent(saved.markets, 4) ? saved.markets : null;
    const finance = recent(market, 4) && (!pick || market.date > pick.date) ? market : pick;
    const gambling = recent(saved.gambling, 7) ? saved.gambling : null;
    [finance, gambling].forEach((story, i) => {
      const a = slots[i];
      const original = defaults[i];
      a.href = story ? story.url : original.href;
      a.querySelector('.headline-meta span').textContent = story ?
        story.source + ' · ' + dateLabel.format(Date.parse(story.date)) :
        original.querySelector('.headline-meta span').textContent;
      a.querySelector('.headline-text').textContent = story ? story.title : original.querySelector('.headline-text').textContent;
      a.querySelector('.headline-arrow').textContent = story ? '↗' : '→';
    });
  }

  async function read(url, accept) {
    try {
      const response = await fetch(url, {signal:AbortSignal.timeout(8000)});
      if (!response.ok) return;
      accept(await response.json());
      render();
    } catch { /* Each source can fail independently. */ }
  }
  function refresh() {
    if (document.hidden) return;
    render();
    read('/data/home_headlines.json', data => { saved = data || {}; });
    read(brief, data => { market = topMarket(data?.news?.headlines); });
  }
  refresh();
  setInterval(refresh, 15 * 60 * 1000);
  document.addEventListener('visibilitychange', refresh);
})();
