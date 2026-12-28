/* The Tilted Gent — links to reports. A report link's href is the report's own address (reports/aapl_analysis.html), the
   one search engines index and the one that gets copied, opened in a new tab or followed without JS. A plain click on it
   opens the report in the site's viewer (reports/view.html) instead. Loaded by the pages that link to reports. A link
   inside an element with data-list (the Stocks tab, set by reports/index.js) hands the viewer that filtered list, so its
   back link returns to it. */
(function(){
  var REPORT = /^\/reports\/((?:(?:etf|crypto|fixed|indicators)\/)?[a-z0-9][a-z0-9.\-]*)_analysis\.html$/;
  document.addEventListener('click', function(e){
    if(e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest('a[href]');
    if(!a || a.target || a.hasAttribute('download') || a.origin !== location.origin || a.hash || a.search) return;
    var m = REPORT.exec(a.pathname);
    if(!m) return;
    e.preventDefault();
    var box = a.closest('[data-list]'), list = box && box.getAttribute('data-list');
    location.assign('/reports/view.html?r=' + m[1] + (list ? '&list=' + encodeURIComponent(list) : ''));
  });
})();
