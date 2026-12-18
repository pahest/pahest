// Search on a list of sessions, and "Expand all" on a session page. The pages also work without it.
(function () {
  var q = document.getElementById('q');
  if (q) {
    var rows = [].slice.call(document.querySelectorAll('li[data-s]'));
    var sections = [].slice.call(document.querySelectorAll('main section'));
    var run = function () {
      var words = q.value.toLowerCase().split(/\s+/).filter(Boolean), found = 0;
      rows.forEach(function (r) {
        var ok = words.every(function (w) { return r.getAttribute('data-s').indexOf(w) >= 0; });
        r.hidden = !ok;
        if (ok) found++;
      });
      sections.forEach(function (s) { s.hidden = !s.querySelector('li:not([hidden])'); });
      document.getElementById('none').hidden = found > 0;
      try { history.replaceState(null, '', words.length ? '#' + encodeURIComponent(q.value) : location.pathname); } catch (e) {}
    };
    try { if (location.hash.length > 1) q.value = decodeURIComponent(location.hash.slice(1)); } catch (e) {}
    q.addEventListener('input', run);
    window.addEventListener('pageshow', run);
    run();
  }
  // A printed page shows everything, folded parts too.
  window.addEventListener('beforeprint', function () {
    [].forEach.call(document.querySelectorAll('main details'), function (d) { d.open = true; });
  });
  var b = document.getElementById('expand');
  if (b) b.addEventListener('click', function () {
    var open = b.textContent === 'Expand all';
    [].forEach.call(document.querySelectorAll('main details'), function (d) { d.open = open; });
    b.textContent = open ? 'Collapse all' : 'Expand all';
  });
})();
