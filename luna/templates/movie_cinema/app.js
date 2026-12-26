(function () {
  'use strict';
  const M = window.LUNA_MOVIE_MANIFEST;
  if (!M) return;

  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  const UI_THEMES = {
    cinema:  { mark: '🎬', defaultMode: 'dark',  label: 'Cinema Theater' },
    hanime:  { mark: '🌸', defaultMode: 'dark',  label: 'Hanime Video Shelf' },
    minimal: { mark: '▶',  defaultMode: 'light', label: 'Minimal Video Grid' },
  };
  const uiTheme = UI_THEMES[M.ui_theme] ? M.ui_theme : 'cinema';
  const tMeta = UI_THEMES[uiTheme];
  document.documentElement.setAttribute('data-ui', uiTheme);

  const modeKey = 'luna_movie_mode_' + uiTheme;
  let savedMode = null;
  try { savedMode = localStorage.getItem(modeKey); } catch (e) {}
  document.documentElement.setAttribute('data-mode', savedMode || tMeta.defaultMode);
  if ($('#modeBtn')) {
    $('#modeBtn').onclick = () => {
      const nxt = document.documentElement.getAttribute('data-mode') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-mode', nxt);
      try { localStorage.setItem(modeKey, nxt); } catch (e) {}
    };
  }

  const title = M.title || 'Offline Movie Library';
  document.title = title;
  if ($('#brandMark')) $('#brandMark').textContent = tMeta.mark;
  if ($('#brand')) $('#brand').textContent = title;
  if ($('#brandSub')) $('#brandSub').textContent = tMeta.label;
  if ($('#heroTitle')) $('#heroTitle').textContent = title;
  if ($('#heroSub')) $('#heroSub').textContent = M.subtitle || `${tMeta.label} · 100% offline`;

  const movies = M.movies || [];
  const genres = ['All'].concat(M.genres || []);
  const subbedCount = movies.filter(m => (m.subTracks || []).length > 0).length;

  if ($('#heroStats')) {
    const bits = [`${movies.length} movie${movies.length === 1 ? '' : 's'}`];
    if (subbedCount) bits.push(`${subbedCount} with subtitles`);
    if ((M.genres || []).length) bits.push(`${M.genres.length} genres`);
    $('#heroStats').innerHTML = bits.map(b => `<span class="stat">${esc(b)}</span>`).join('');
  }
  if ($('#footRight')) $('#footRight').textContent = `${movies.length} videos · ${(M.genres || []).length} genres`;

  let curGenre = 'All';
  let curQ = '';
  let curSort = 'default';

  function getFiltered() {
    const toks = curQ.toLowerCase().trim().split(/\s+/).filter(Boolean);
    let list = movies.filter(m => {
      if (curGenre !== 'All' && !(m.genres || []).includes(curGenre)) return false;
      if (!toks.length) return true;
      const subsTxt = (m.subTracks || []).map(t => `${t.lang} ${t.label}`).join(' ');
      const hay = `${m.title} ${m.year || ''} ${m.director || ''} ${m.synopsis || ''} ${(m.genres || []).join(' ')} ${subsTxt}`.toLowerCase();
      return toks.every(t => hay.includes(t));
    });
    if (curSort === 'title') list = list.slice().sort((a, b) => (a.title || '').localeCompare(b.title || ''));
    else if (curSort === 'year_desc') list = list.slice().sort((a, b) => (Number(b.year) || 0) - (Number(a.year) || 0));
    else if (curSort === 'dur_desc') list = list.slice().sort((a, b) => (Number(b.duration_sec) || 0) - (Number(a.duration_sec) || 0));
    return list;
  }

  function renderChips() {
    const el = $('#chips');
    if (!el) return;
    el.innerHTML = '';
    if (genres.length <= 1) return;
    genres.forEach(g => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'chip';
      b.textContent = g;
      b.setAttribute('aria-pressed', String(curGenre === g));
      b.onclick = () => { curGenre = (curGenre === g && g !== 'All') ? 'All' : g; renderAll(); };
      el.appendChild(b);
    });
  }

  function renderCatalog() {
    const list = getFiltered();
    const grid = $('#catalog');
    const empty = $('#empty');
    if ($('#hits')) $('#hits').textContent = `${list.length} / ${movies.length}`;
    if (!grid) return;
    if (!list.length) {
      grid.innerHTML = '';
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    grid.innerHTML = list.map(m => {
      const subs = m.subTracks || [];
      const subBadge = subs.length
        ? `<span class="badge-bl">CC ${esc(subs.map(s => (s.lang || 'SUB').toUpperCase()).slice(0, 3).join('/'))}</span>`
        : '';
      const durBadge = m.duration_str ? `<span class="badge-br">${esc(m.duration_str)}</span>` : '';
      const resBadge = m.resolution ? `<span class="badge-tl">${esc(m.resolution)}</span>` : '';
      const img = m.thumb ? `<img src="${esc(m.thumb)}" alt="" loading="lazy" decoding="async">` : '';
      const meta = [m.year, m.director, m.size_mb != null ? `${Number(m.size_mb).toFixed(1)} MB` : ''].filter(Boolean).join(' · ');
      const tags = (m.genres || []).slice(0, 3).map(g => `<span class="tag">${esc(g)}</span>`).join('');
      const desc = m.synopsis ? `<p class="cdesc">${esc(m.synopsis)}</p>` : '';
      return `<a class="card" href="${esc(m.page)}">
        <div class="thumb">${img}<span class="play-ov">▶</span>${resBadge}${subBadge}${durBadge}</div>
        <div class="cbody">
          <div class="ctitle">${esc(m.title)}</div>
          ${meta ? `<div class="cmeta">${esc(meta)}</div>` : ''}
          ${desc}
          ${tags ? `<div class="ctags">${tags}</div>` : ''}
        </div>
      </a>`;
    }).join('');
  }

  function renderAll() { renderChips(); renderCatalog(); }
  if ($('#q')) $('#q').addEventListener('input', e => { curQ = e.target.value; renderCatalog(); });
  if ($('#sform')) $('#sform').addEventListener('submit', e => e.preventDefault());
  if ($('#sortSel')) $('#sortSel').addEventListener('change', e => { curSort = e.target.value; renderCatalog(); });

  renderAll();
})();
