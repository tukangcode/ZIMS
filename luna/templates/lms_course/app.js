(function () {
  'use strict';
  const M = window.LUNA_MANIFEST;
  if (!M) return;

  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  const STORE_KEY = 'luna_lms_done_' + (M.slug || 'course');
  let doneSet = new Set(JSON.parse(localStorage.getItem(STORE_KEY) || '[]'));
  const saveDone = () => localStorage.setItem(STORE_KEY, JSON.stringify([...doneSet]));

  const theme = localStorage.getItem('luna_reader_theme') || 'dark';
  document.documentElement.setAttribute('data-theme', theme);
  $('#themeBtn').onclick = () => {
    const nxt = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', nxt);
    localStorage.setItem('luna_reader_theme', nxt);
  };
  $('#menuBtn').onclick = () => $('#sidebar').classList.toggle('closed');

  const lessons = M.lessons || [];
  let curIdx = -1;

  $('#brand').textContent = M.title || 'Offline Course';
  $('#brandsub').textContent = M.subtitle || `${lessons.length} lessons`;
  $('#wTitle').textContent = M.title || 'Offline Course';
  $('#wDesc').textContent = M.description || `${lessons.length} structured offline lessons ready to study without internet.`;
  document.title = M.title || 'Offline Course';

  function updateProgress() {
    const n = lessons.length || 1;
    const d = lessons.filter(l => doneSet.has(l.slug)).length;
    $('#progTxt').textContent = `${d} / ${lessons.length} completed`;
    $('#progFill').style.width = Math.round((100 * d) / n) + '%';
  }

  function renderTree(filter) {
    const q = (filter || '').toLowerCase().trim();
    const byMod = new Map();
    lessons.forEach((l, i) => {
      if (q && !`${l.title} ${l.module} ${l.summary || ''}`.toLowerCase().includes(q)) return;
      const mod = l.module || 'General';
      if (!byMod.has(mod)) byMod.set(mod, []);
      byMod.get(mod).push({ l, i });
    });
    const tree = $('#tree');
    tree.innerHTML = '';
    for (const [mod, items] of byMod.entries()) {
      const mh = document.createElement('div');
      mh.className = 'mod-h'; mh.textContent = mod;
      tree.appendChild(mh);
      items.forEach(({ l, i }) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'litem' + (i === curIdx ? ' active' : '') + (doneSet.has(l.slug) ? ' done' : '');
        b.innerHTML = `<span class="ck">${doneSet.has(l.slug) ? '✓' : ''}</span><span>${esc(l.title)}</span>`;
        b.onclick = () => openLesson(i);
        tree.appendChild(b);
      });
    }
  }

  function openLesson(i) {
    if (i < 0 || i >= lessons.length) return;
    curIdx = i;
    const l = lessons[i];
    $('#welcome').hidden = true;
    $('#lessonView').hidden = false;
    $('#lMod').textContent = l.module || 'Module';
    $('#lTitle').textContent = l.title;
    $('#chkDone').checked = doneSet.has(l.slug);

    const sum = $('#lSummary');
    if (l.summary) { sum.hidden = false; sum.textContent = 'Key Takeaway: ' + l.summary; }
    else sum.hidden = true;

    const c = $('#lContent');
    if (l.kind === 'video') {
      c.innerHTML = `<video controls playsinline src="${esc(l.href)}"></video>`;
    } else if (l.kind === 'pdf') {
      c.innerHTML = `<iframe src="${esc(l.href)}"></iframe><p><a href="${esc(l.href)}" target="_blank">Open PDF directly ↗</a></p>`;
    } else {
      c.innerHTML = `<iframe src="${esc(l.href)}" sandbox="allow-same-origin allow-scripts"></iframe>`;
    }

    $('#btnPrev').disabled = i <= 0;
    $('#btnNext').disabled = i >= lessons.length - 1;
    location.hash = '#/lesson/' + encodeURIComponent(l.slug);
    renderTree($('#q').value);
    updateProgress();
  }

  $('#chkDone').onchange = e => {
    if (curIdx < 0) return;
    const slug = lessons[curIdx].slug;
    if (e.target.checked) doneSet.add(slug);
    else doneSet.delete(slug);
    saveDone();
    updateProgress();
    renderTree($('#q').value);
  };
  $('#btnPrev').onclick = () => openLesson(curIdx - 1);
  $('#btnNext').onclick = () => openLesson(curIdx + 1);
  $('#btnStart').onclick = () => openLesson(0);
  $('#q').oninput = e => renderTree(e.target.value);

  updateProgress();
  renderTree('');
  const m = location.hash.match(/^#\/lesson\/(.+)$/);
  if (m) {
    const idx = lessons.findIndex(l => l.slug === decodeURIComponent(m[1]));
    if (idx >= 0) openLesson(idx);
  }
})();
