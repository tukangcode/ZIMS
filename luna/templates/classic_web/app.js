(function () {
  'use strict';
  const M = window.LUNA_MANIFEST;
  if (!M) return;
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  $('#brand').textContent = M.title || 'Web Archive';
  $('#brandsub').textContent = M.subtitle || '';
  $('#footMeta').textContent = `${(M.pages || []).length} archived pages`;
  document.title = M.title || 'Web Archive';

  const pages = M.pages || [];
  function render(q) {
    const toks = (q || '').toLowerCase().trim().split(/\s+/).filter(Boolean);
    const list = pages.filter(p => !toks.length || toks.every(t => `${p.title} ${p.orig_url || ''} ${p.href} ${p.excerpt || ''}`.toLowerCase().includes(t)));
    $('#hits').textContent = `${list.length} / ${pages.length} pages`;
    $('#empty').hidden = list.length > 0;
    $('#list').innerHTML = list.map(p => `
      <a class="row" href="${esc(p.href)}">
        <div>
          <b>${esc(p.title || p.href)}</b>
          <small>${esc(p.orig_url || p.href)}</small>
        </div>
        <span style="color:#7c6cf6;font-weight:700">Open →</span>
      </a>`).join('');
  }
  $('#q').oninput = e => render(e.target.value);
  render('');
})();
