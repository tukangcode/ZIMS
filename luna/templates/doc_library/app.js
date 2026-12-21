(function () {
  'use strict';
  const M = window.LUNA_MANIFEST;
  if (!M) return;

  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  const UI_THEMES = {
    kindle:      { mark: '📚', defaultMode: 'dark',  label: 'Kindle Bookshelf' },
    openlibrary: { mark: '🏛', defaultMode: 'light', label: 'Open Library' },
    gutenberg:   { mark: '§',  defaultMode: 'light', label: 'Project Gutenberg' },
    minimal:     { mark: '▤',  defaultMode: 'light', label: 'Minimal Library' },
  };

  const uiTheme = UI_THEMES[M.ui_theme] ? M.ui_theme : 'kindle';
  const tMeta = UI_THEMES[uiTheme];
  document.documentElement.setAttribute('data-ui', uiTheme);

  const modeKey = 'luna_doc_mode_' + uiTheme;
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

  const title = M.title || 'Offline Library';
  document.title = title;
  if ($('#brandMark')) $('#brandMark').textContent = tMeta.mark;
  if ($('#brand')) $('#brand').textContent = title;
  if ($('#brandSub')) $('#brandSub').textContent = M.subtitle || tMeta.label;
  if ($('#heroTitle')) $('#heroTitle').textContent = title;
  if ($('#heroSub')) $('#heroSub').textContent = M.subtitle || `${tMeta.label} · 100% offline`;
  if ($('#footLeft')) $('#footLeft').textContent = `${tMeta.label} · Built with Luna`;

  const pages = M.pages || [];
  const cats = ['All'].concat(M.categories || []);
  const formats = ['All'].concat([...new Set(pages.map(p => (p.format || 'DOC').toUpperCase()))].sort());

  const pdfCount = pages.filter(p => (p.format || '').toUpperCase() === 'PDF').length;
  const epubCount = pages.filter(p => (p.format || '').toUpperCase() === 'EPUB').length;
  if ($('#heroStats')) {
    const bits = [`${pages.length} book${pages.length === 1 ? '' : 's'}`];
    if (pdfCount) bits.push(`${pdfCount} PDF`);
    if (epubCount) bits.push(`${epubCount} EPUB`);
    if ((M.categories || []).length) bits.push(`${M.categories.length} shelves`);
    $('#heroStats').innerHTML = bits.map(b => `<span class="stat">${esc(b)}</span>`).join('');
  }
  if ($('#footRight')) $('#footRight').textContent = `${pages.length} items · ${(M.categories || []).length} categories`;

  let curCat = 'All';
  let curFmt = 'All';
  let curAZ = 'All';
  let curQ = '';
  let curSort = 'default';

  const COVER_PALETTES = [
    'linear-gradient(145deg,#1e3a5f,#0f2036)',
    'linear-gradient(145deg,#6b2737,#3b151e)',
    'linear-gradient(145deg,#1b4d3e,#0e2c23)',
    'linear-gradient(145deg,#4a3b69,#291f3d)',
    'linear-gradient(145deg,#8a4b16,#4e2809)',
    'linear-gradient(145deg,#2c4a52,#16282d)',
    'linear-gradient(145deg,#5a3d2b,#311f15)',
    'linear-gradient(145deg,#2a3b6c,#141d38)',
  ];
  function bookCover(p) {
    return p.cover ? `<img class="book-cover" loading="lazy" decoding="async" alt="" src="${esc(p.cover)}">` : '';
  }
  function coverBg(str) {
    let h = 0;
    const s = String(str || '');
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return COVER_PALETTES[h % COVER_PALETTES.length];
  }

  function bookMetaLine(p) {
    const bits = [];
    if (p.author) bits.push(p.author);
    if (p.pages_count) bits.push(`${p.pages_count} p.`);
    if (p.chapters) bits.push(`${p.chapters} ch.`);
    if (p.size_mb != null) bits.push(`${Number(p.size_mb).toFixed(1)} MB`);
    return bits.join(' · ');
  }

  function getFiltered() {
    const toks = curQ.toLowerCase().trim().split(/\s+/).filter(Boolean);
    let list = pages.filter(p => {
      if (curCat !== 'All' && !(p.categories || []).includes(curCat)) return false;
      if (curFmt !== 'All' && (p.format || 'DOC').toUpperCase() !== curFmt) return false;
      if (uiTheme === 'gutenberg' && curAZ !== 'All') {
        const ch = (p.title || '').trim().charAt(0).toUpperCase();
        const key = /^[A-Z]$/.test(ch) ? ch : '#';
        if (key !== curAZ) return false;
      }
      if (!toks.length) return true;
      const hay = `${p.title} ${p.author || ''} ${p.format || ''} ${p.summary || ''} ${p.excerpt || ''} ${(p.categories || []).join(' ')} ${(p.headings || []).join(' ')}`.toLowerCase();
      return toks.every(t => hay.includes(t));
    });
    if (curSort === 'title') list = list.slice().sort((a, b) => (a.title || '').localeCompare(b.title || ''));
    else if (curSort === 'author') list = list.slice().sort((a, b) => (a.author || 'zzz').localeCompare(b.author || 'zzz'));
    return list;
  }

  function renderNavs() {
    const chips = $('#chips');
    if (chips) {
      chips.innerHTML = '';
      if (cats.length > 1) {
        cats.forEach(c => {
          const b = document.createElement('button');
          b.type = 'button'; b.className = 'chip'; b.textContent = c;
          b.setAttribute('aria-pressed', String(curCat === c));
          b.onclick = () => { curCat = (curCat === c && c !== 'All') ? 'All' : c; renderAll(); };
          chips.appendChild(b);
        });
      }
      if (formats.length > 2) {
        formats.slice(1).forEach(fmt => {
          const b = document.createElement('button');
          b.type = 'button'; b.className = 'chip'; b.textContent = fmt;
          b.setAttribute('aria-pressed', String(curFmt === fmt));
          b.onclick = () => { curFmt = (curFmt === fmt) ? 'All' : fmt; renderAll(); };
          chips.appendChild(b);
        });
      }
    }

    const sideCats = $('#sideCats');
    if (sideCats) {
      sideCats.innerHTML = '';
      cats.forEach(c => {
        const cnt = c === 'All' ? pages.length : pages.filter(p => (p.categories || []).includes(c)).length;
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'side-item';
        b.setAttribute('aria-pressed', String(curCat === c));
        b.innerHTML = `<span>${esc(c)}</span><span class="cnt">${cnt}</span>`;
        b.onclick = () => { curCat = c; renderAll(); };
        sideCats.appendChild(b);
      });
    }

    const sideFmts = $('#sideFmts');
    if (sideFmts) {
      sideFmts.innerHTML = '';
      formats.forEach(f => {
        const cnt = f === 'All' ? pages.length : pages.filter(p => (p.format || 'DOC').toUpperCase() === f).length;
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'side-item';
        b.setAttribute('aria-pressed', String(curFmt === f));
        b.innerHTML = `<span>${esc(f)}</span><span class="cnt">${cnt}</span>`;
        b.onclick = () => { curFmt = f; renderAll(); };
        sideFmts.appendChild(b);
      });
    }

    const az = $('#azBar');
    if (az) {
      if (uiTheme === 'gutenberg' && pages.length > 0) {
        az.hidden = false;
        const letters = new Set(pages.map(p => {
          const ch = (p.title || '').trim().charAt(0).toUpperCase();
          return /^[A-Z]$/.test(ch) ? ch : '#';
        }));
        const keys = ['All'].concat([...letters].sort());
        az.innerHTML = '';
        keys.forEach(k => {
          const b = document.createElement('button');
          b.type = 'button'; b.textContent = k;
          b.setAttribute('aria-pressed', String(curAZ === k));
          b.onclick = () => { curAZ = k; renderAll(); };
          az.appendChild(b);
        });
      } else {
        az.hidden = true;
      }
    }
  }

  function renderCatalog() {
    const cat = $('#catalog');
    if (!cat) return;
    const list = getFiltered();
    if ($('#hits')) $('#hits').textContent = list.length === pages.length ? `${pages.length} books` : `${list.length} / ${pages.length}`;
    if ($('#empty')) $('#empty').hidden = list.length > 0;
    if (!list.length) { cat.innerHTML = ''; return; }

    if (uiTheme === 'kindle') {
      cat.innerHTML = `<div class="kindle-grid">${list.map(p => `
        <div class="k-card">
          <a href="${esc(p.href)}" style="text-decoration:none;color:inherit">
            <div class="k-cover" style="background:${coverBg(p.title)}">
              ${bookCover(p)}<div class="k-cover-top">
                <span>${esc((p.categories && p.categories[0]) || 'Library')}</span>
                <span class="k-fmt">${esc((p.format || 'DOC').toUpperCase())}</span>
              </div>
              <div class="k-cover-title">${esc(p.title)}</div>
              <div class="k-cover-author">${esc(p.author || '')}</div>
            </div>
          </a>
          <div class="k-body">
            <a class="k-title" href="${esc(p.href)}" style="color:var(--txt)">${esc(p.title)}</a>
            <div class="k-meta">${esc(bookMetaLine(p) || (p.categories || []).join(', '))}</div>
            <div class="k-actions">
              <a class="btn-read" href="${esc(p.href)}">Read Now</a>
              ${p.download_href ? `<a class="btn-dl" href="${esc(p.download_href)}" download title="Download original">⬇</a>` : ''}
            </div>
          </div>
        </div>`).join('')}</div>`;
    } else if (uiTheme === 'openlibrary') {
      cat.innerHTML = `<div class="ol-list">${list.map(p => `
        <article class="ol-row">
          <a href="${esc(p.href)}" class="ol-thumb" style="background:${coverBg(p.title)};text-decoration:none">
            <span>${esc((p.format || 'DOC').toUpperCase())}</span>
            ${bookCover(p)}<span class="ol-thumb-t">${esc(p.title)}</span>
          </a>
          <div class="ol-info">
            <h3><a href="${esc(p.href)}">${esc(p.title)}</a></h3>
            <div class="ol-author">${esc(p.author ? `by ${p.author}` : '')}${p.author && bookMetaLine(p) ? ' · ' : ''}${esc(bookMetaLine(p).replace(p.author ? p.author + ' · ' : '', ''))}</div>
            <div class="ol-desc">${esc(p.summary || p.excerpt || '')}</div>
            <div class="ol-tags">${(p.categories || []).map(t => `<span class="ol-tag">${esc(t)}</span>`).join('')}</div>
          </div>
          <div class="ol-cta">
            <a class="ol-btn" href="${esc(p.href)}">Read Book</a>
            ${p.download_href ? `<a class="ol-btn sec" href="${esc(p.download_href)}" download>Download</a>` : ''}
          </div>
        </article>`).join('')}</div>`;
    } else if (uiTheme === 'gutenberg') {
      cat.innerHTML = `<div class="gb-wrap"><table class="gb-table">
        <thead><tr><th>#</th><th>Title</th><th>Author</th><th>Format</th><th>Details</th><th>File</th></tr></thead>
        <tbody>${list.map((p, i) => `
          <tr>
            <td class="gb-num">${i + 1}</td>
            <td>${bookCover(p)}<a class="gb-title" href="${esc(p.href)}">${esc(p.title)}</a></td>
            <td>${esc(p.author || '—')}</td>
            <td><span class="gb-fmt">${esc((p.format || 'DOC').toUpperCase())}</span></td>
            <td>${esc(bookMetaLine(p).replace(p.author ? p.author + ' · ' : '', '') || (p.categories || []).join(', '))}</td>
            <td>${p.download_href ? `<a href="${esc(p.download_href)}" download>Download</a>` : `<a href="${esc(p.href)}">Read</a>`}</td>
          </tr>`).join('')}
        </tbody></table></div>`;
    } else {
      cat.innerHTML = `<div class="min-grid">${list.map(p => `
        <a class="min-card" href="${esc(p.href)}">
          ${bookCover(p)}<div class="min-top"><span>${esc((p.format || 'DOC').toUpperCase())}</span><span>${esc((p.categories && p.categories[0]) || '')}</span></div>
          <h3>${esc(p.title)}</h3>
          <p>${esc(p.summary || p.excerpt || '')}</p>
          <div class="min-meta">${esc(bookMetaLine(p))}</div>
        </a>`).join('')}</div>`;
    }
  }

  function renderAll() {
    renderNavs();
    renderCatalog();
  }

  if ($('#q')) {
    $('#q').oninput = e => { curQ = e.target.value; renderCatalog(); };
    $('#sform').onsubmit = e => { e.preventDefault(); curQ = $('#q').value; renderCatalog(); };
    document.addEventListener('keydown', e => {
      if (e.key === '/' && document.activeElement !== $('#q')) { e.preventDefault(); $('#q').focus(); }
    });
  }
  if ($('#sortSel')) {
    $('#sortSel').onchange = e => { curSort = e.target.value; renderCatalog(); };
  }

  renderAll();
})();
