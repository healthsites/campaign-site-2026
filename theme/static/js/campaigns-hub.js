/* /campaigns/: search, region filter and map card for the Africa hub.
   The page works without this script: the map, its countries and the region
   tabs are ordinary links to the country cards. This script adds the
   Map | Tiles switch, search, filtering and the hover card. */
(function () {
  'use strict';
  var hub = document.getElementById('countries');
  var maps = Array.prototype.slice.call(document.querySelectorAll('.hub-map'));
  if (!hub || !maps.length) return;

  var cards = Array.prototype.slice.call(hub.querySelectorAll('.hub-card'));
  var sections = Array.prototype.slice.call(hub.querySelectorAll('.hub-region'));
  var tabs = Array.prototype.slice.call(document.querySelectorAll('.hub-regions a'));
  // Every clickable country on both maps (tiles and outlines), grouped by ISO3 code
  var tiles = Array.prototype.slice.call(document.querySelectorAll('.hub-map a[data-iso]'));
  var tileByIso = {};
  tiles.forEach(function (t) {
    var iso = t.getAttribute('data-iso');
    (tileByIso[iso] = tileByIso[iso] || []).push(t);
  });

  var form = document.querySelector('.hub-search');
  var input = document.getElementById('hub-q');
  var statusLine = document.querySelector('.hub-search-status');
  var toolbar = document.querySelector('.hub-toolbar');
  var takingPart = document.getElementById('hub-taking-part');
  var empty = document.querySelector('.hub-empty');
  var tip = document.querySelector('.hub-tip');
  var card = document.querySelector('.hub-map-card');
  var switcher = document.querySelector('.hub-map-switch');

  var state = { region: 'all', query: '', takingPart: false };

  function fold(s) {
    return (s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
      .replace(/['’\-.]/g, ' ').replace(/\s+/g, ' ').trim();
  }
  function track(name, data) {
    if (window.umami && typeof window.umami.track === 'function') window.umami.track(name, data);
  }
  function matches(c) {
    if (state.region !== 'all' && c.getAttribute('data-region') !== state.region) return false;
    if (state.takingPart && c.getAttribute('data-status') === 'open') return false;
    if (!state.query) return true;
    return c.getAttribute('data-search').split('|').some(function (n) {
      return n.indexOf(state.query) === 0 || n.indexOf(' ' + state.query) !== -1;
    });
  }

  function apply() {
    var shown = [];
    cards.forEach(function (c) {
      var ok = matches(c);
      c.hidden = !ok;
      (tileByIso[c.getAttribute('data-iso')] || []).forEach(function (t) { t.classList.toggle('is-match', ok); });
      if (ok) shown.push(c);
    });
    sections.forEach(function (s) {
      s.hidden = !s.querySelector('.hub-card:not([hidden])');
    });
    var filtered = state.region !== 'all' || state.query || state.takingPart;
    maps.forEach(function (m) { m.classList.toggle('is-filtered', !!filtered); });
    empty.hidden = shown.length > 0;
    if (statusLine) {
      statusLine.textContent = state.query
        ? (shown.length === 1 ? '1 country matches.' : shown.length + ' countries match.')
        : '';
    }
    return shown;
  }

  function clearFilters() {
    state = { region: 'all', query: '', takingPart: false };
    if (input) input.value = '';
    if (takingPart) takingPart.checked = false;
    tabs.forEach(function (a) { a.classList.toggle('is-active', a.getAttribute('data-region') === 'all'); });
    apply();
  }

  function select(iso, scroll) {
    cards.forEach(function (c) { c.classList.remove('is-selected'); });
    tiles.forEach(function (t) { t.classList.remove('is-selected'); });
    var c = document.getElementById('country-' + iso);
    if (!c) return;
    if (c.hidden) clearFilters();
    c.classList.add('is-selected');
    (tileByIso[iso] || []).forEach(function (t) {
      t.classList.add('is-selected');
      if (t.classList.contains('shape')) t.parentNode.appendChild(t); // draw the outline on top of its neighbours
    });
    if (history.replaceState) history.replaceState(null, '', '#country-' + iso);
    if (scroll) {
      var smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      c.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'center' });
    }
  }

  /* Search */
  if (form && input) {
    form.hidden = false;
    input.addEventListener('input', function () {
      state.query = fold(input.value);
      var shown = apply();
      // Picking a name from the list selects that country.
      var exact = shown.filter(function (c) {
        return c.getAttribute('data-search').split('|').indexOf(state.query) !== -1;
      });
      if (exact.length === 1 && state.query.length > 2) {
        select(exact[0].getAttribute('data-iso'), false);
      }
    });
    input.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      var shown = apply();
      if (shown.length) {
        var iso = shown[0].getAttribute('data-iso');
        select(iso, true);
        track('Hub Search Select', { country: iso });
      }
    });
  }

  /* Region tabs */
  tabs.forEach(function (a) {
    a.addEventListener('click', function (e) {
      e.preventDefault();
      state.region = a.getAttribute('data-region');
      tabs.forEach(function (b) { b.classList.toggle('is-active', b === a); });
      apply();
      hub.scrollIntoView({ behavior: 'auto', block: 'start' });
    });
  });

  /* Only countries taking part */
  if (toolbar && takingPart) {
    toolbar.hidden = false;
    takingPart.addEventListener('change', function () {
      state.takingPart = takingPart.checked;
      apply();
    });
  }

  /* Map tiles: a mini card on hover or focus, select on click */
  function showTip(t) {
    var c = document.getElementById('country-' + t.getAttribute('data-iso'));
    if (!c || !tip || !card) return;
    var chip = c.querySelector('.hub-chips');
    var name = c.querySelector('h4').textContent;
    var m = c.querySelector('.hub-meaning');
    var meaning = m ? m.textContent : 'No campaign yet.';
    var stats = Array.prototype.map.call(c.querySelectorAll('.hub-stats div'), function (d) {
      var dt = d.querySelector('dt').textContent;
      return d.querySelector('dd').textContent + ' ' + dt.charAt(0).toLowerCase() + dt.slice(1);
    }).join(' · ');
    tip.innerHTML = '';
    var b = document.createElement('b'); b.textContent = name; tip.appendChild(b);
    if (chip) tip.appendChild(chip.cloneNode(true));
    var p = document.createElement('p'); p.textContent = meaning; tip.appendChild(p);
    if (stats) { var q = document.createElement('p'); q.textContent = stats; tip.appendChild(q); }
    tip.hidden = false;
    var r = t.getBoundingClientRect(), box = card.getBoundingClientRect();
    var left = r.left - box.left + r.width + 8;
    if (left + tip.offsetWidth > box.width) left = r.left - box.left - tip.offsetWidth - 8;
    var top = Math.max(8, Math.min(r.top - box.top - 10, box.height - tip.offsetHeight - 8));
    tip.style.left = Math.max(8, left) + 'px';
    tip.style.top = top + 'px';
  }
  function hideTip() { if (tip) tip.hidden = true; }
  tiles.forEach(function (t) {
    t.addEventListener('mouseenter', function () { showTip(t); });
    t.addEventListener('focus', function () { showTip(t); });
    t.addEventListener('mouseleave', hideTip);
    t.addEventListener('blur', hideTip);
    t.addEventListener('click', function (e) {
      e.preventDefault();
      hideTip();
      select(t.getAttribute('data-iso'), true);
    });
  });

  /* Map | Tiles switch; the choice is remembered in this browser */
  function showView(view) {
    if (!switcher) return;
    // SVG elements have no .hidden property, so set the attribute itself
    maps.forEach(function (m) { m.toggleAttribute('hidden', m.getAttribute('data-view') !== view); });
    Array.prototype.forEach.call(switcher.querySelectorAll('button'), function (b) {
      b.setAttribute('aria-pressed', String(b.getAttribute('data-view') === view));
    });
    hideTip();
  }
  if (switcher) {
    switcher.hidden = false;
    var saved = null;
    try { saved = window.localStorage.getItem('hub-map-view'); } catch (e) { /* storage blocked */ }
    if (saved === 'map' || saved === 'tiles') showView(saved);
    switcher.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-view]');
      if (!b) return;
      var view = b.getAttribute('data-view');
      showView(view);
      try { window.localStorage.setItem('hub-map-view', view); } catch (e2) { /* storage blocked */ }
    });
  }

  /* Arriving with #country-XXX in the address */
  var m = /^#country-([A-Z]{3})$/.exec(location.hash);
  if (m) select(m[1], false);
  apply();
})();
