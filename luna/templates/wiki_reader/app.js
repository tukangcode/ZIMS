(function () {
  'use strict';
  const M = window.LUNA_MANIFEST;
  if (!M) return;

  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  const savedTheme = localStorage.getItem('luna_reader_theme') || 'dark';
  document.documentElement.setAttribute('data-theme', savedTheme);
  if ($('#themeBtn')) {
    $('#themeBtn').onclick = () => {
      const nxt = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', nxt);
      localStorage.setItem('luna_reader_theme', nxt);
    };
  }

  if ($('#brand')) $('#brand').textContent = M.title || 'Offline Archive';
  if ($('#brandsub')) $('#brandsub').textContent = M.subtitle || '';
  if ($('#footMeta')) $('#footMeta').textContent = `${(M.pages || []).length} articles · ${(M.categories || []).length} categories`;
  document.title = M.title || 'Luna Archive';

  const pages = M.pages || [];
  const cats = ['All'].concat(M.categories || []);
  let curCat = 'All';
  let curQ = '';

  function renderChips() {
    const wrap = $('#chips');
    if (!wrap) return;
    wrap.innerHTML = '';
    if (cats.length <= 1) return;
    cats.forEach(c => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'chip'; b.textContent = c;
      b.setAttribute('aria-pressed', String(curCat === c));
      b.onclick = () => { curCat = (curCat === c && c !== 'All') ? 'All' : c; renderChips(); renderGrid(); };
      wrap.appendChild(b);
    });
  }

  function renderGrid() {
    const grid = $('#grid');
    if (!grid) return;
    const toks = curQ.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const list = pages.filter(p => {
      if (curCat !== 'All' && !(p.categories || []).includes(curCat)) return false;
      if (!toks.length) return true;
      const hay = `${p.title} ${p.summary || ''} ${p.excerpt || ''} ${(p.categories || []).join(' ')} ${(p.headings || []).join(' ')}`.toLowerCase();
      return toks.every(t => hay.includes(t));
    });
    if ($('#hits')) $('#hits').textContent = list.length === pages.length ? `${pages.length} articles` : `${list.length} / ${pages.length}`;
    $('#empty').hidden = list.length > 0;
    grid.innerHTML = list.map(p => `
      <a class="card" href="${esc(p.href)}">
        <h3>${esc(p.title)}</h3>
        <p>${esc(p.summary || p.excerpt || '')}</p>
        <div class="tags">
          ${(p.categories || []).map(t => `<span class="tag">${esc(t)}</span>`).join('')}
          ${(p.backlinks_count > 0) ? `<span class="tag">${p.backlinks_count} backlinks</span>` : ''}
        </div>
      </a>`).join('');
  }

  if ($('#q')) {
    $('#q').oninput = e => { curQ = e.target.value; renderGrid(); };
    $('#sform').onsubmit = e => { e.preventDefault(); curQ = $('#q').value; renderGrid(); };
    document.addEventListener('keydown', e => {
      if (e.key === '/' && document.activeElement !== $('#q')) { e.preventDefault(); $('#q').focus(); }
    });
  }

  renderChips();
  renderGrid();
})();
