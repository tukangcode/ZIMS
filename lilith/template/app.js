/* Table of Gods — Kitchen Archive
   Static, no dependencies, ZIM-safe (relative paths, no network). */
(function () {
  'use strict';

  const M = window.MANIFEST;
  if (!M) { document.body.innerHTML = '<p style="padding:40px;color:#9c8f83">data.js missing.</p>'; return; }

  const V = M.videos;
  const byId = new Map(V.map(v => [v.id, v]));
  const CHIPS = ['All'].concat(M.chipOrder || []);

  const state = {
    q: sessionStorage.getItem('toq') || '',
    cat: sessionStorage.getItem('tocat') || 'All',
    scrollY: 0
  };

  /* ---------------- helpers ---------------- */
  const $ = s => document.querySelector(s);
  const el = (tag, cls, html) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  };
  const esc = s => String(s).replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function fmtDur(sec) {
    if (!sec) return '';
    const m = Math.floor(sec / 60), s = sec % 60;
    return m + ':' + String(s).padStart(2, '0');
  }
  function fmtDate(d) {
    if (!d || d.length !== 8) return '';
    return MONTHS[+d.slice(4, 6) - 1] + ' ' + (+d.slice(6, 8)) + ', ' + d.slice(0, 4);
  }
  function fmtViews(n) {
    if (!n) return '';
    return n.toLocaleString('en-US');
  }
  function fmtSize(b) {
    return (b / 1048576).toFixed(1) + ' MB';
  }
  function tokens(q) {
    return q.toLowerCase().replace(/[’‘]/g, "'").trim().split(/\s+/).filter(Boolean);
  }
  function haystack(v) {
    return (v.title + ' ' + (v.desc || '') + ' ' + v.tags.join(' ') + ' ' + v.id)
      .toLowerCase().replace(/[’‘]/g, "'");
  }
  function escRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  function highlight(text, toks) {
    if (!toks.length) return esc(text);
    const re = new RegExp('(' + toks.map(escRe).join('|') + ')', 'ig');
    let out = '', last = 0, m;
    while ((m = re.exec(text)) !== null) {
      out += esc(text.slice(last, m.index)) + '<mark>' + esc(m[0]) + '</mark>';
      last = m.index + m[0].length;
      if (m[0].length === 0) re.lastIndex++;
    }
    return out + esc(text.slice(last));
  }

  /* ---------------- filtering ---------------- */
  function matches(v, toks) {
    if (state.cat !== 'All' && v.tags.indexOf(state.cat) === -1) return false;
    if (!toks.length) return true;
    const h = haystack(v);
    return toks.every(t => h.indexOf(t) !== -1);
  }

  function filtered() {
    const toks = tokens(state.q);
    return V.filter(v => matches(v, toks));
  }

  /* ---------------- chips ---------------- */
  function renderChips() {
    const wrap = $('#chips');
    wrap.innerHTML = '';
    CHIPS.forEach(name => {
      const b = el('button', 'chip', esc(name));
      b.type = 'button';
      b.setAttribute('aria-pressed', String(state.cat === name));
      b.addEventListener('click', () => {
        state.cat = (state.cat === name && name !== 'All') ? 'All' : name;
        sessionStorage.setItem('tocat', state.cat);
        renderChips();
        renderGrid();
      });
      wrap.appendChild(b);
    });
  }

  /* ---------------- card ---------------- */
  function card(v, toks, small) {
    const a = el('a', 'card');
    a.href = '#/watch/' + encodeURIComponent(v.id);
    a.setAttribute('aria-label', v.title);

    const th = el('div', 'thumb');
    if (v.thumb) {
      const img = document.createElement('img');
      img.src = v.thumb;
      img.alt = '';
      img.loading = 'lazy';
      img.decoding = 'async';
      th.appendChild(img);
    }
    if (v.subs && v.subs.length) th.appendChild(el('div', 'cc', 'CC'));
    if (v.dur) th.appendChild(el('div', 'dur', fmtDur(v.dur)));
    if (!small) {
      th.appendChild(el('div', 'play',
        '<span><svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg></span>'));
    }
    a.appendChild(th);

    const body = el('div', 'cbody');
    body.appendChild(el('h3', null, highlight(v.title, toks)));
    const bits = [];
    if (v.date) bits.push(fmtDate(v.date));
    if (v.tags.length) bits.push(v.tags[0]);
    body.appendChild(el('div', 'sub', esc(bits.join(' · '))));
    a.appendChild(body);
    return a;
  }

  /* ---------------- browse ---------------- */
  function renderGrid() {
    const toks = tokens(state.q);
    const list = filtered();
    const grid = $('#grid');
    const empty = $('#empty');
    grid.innerHTML = '';

    list.forEach(v => grid.appendChild(card(v, toks, false)));

    if (!list.length) {
      empty.hidden = false;
      empty.innerHTML = 'No videos match <b>' + esc(state.q) + '</b>'
        + (state.cat !== 'All' ? ' in <b>' + esc(state.cat) + '</b>' : '') + '.';
    } else {
      empty.hidden = true;
    }

    $('#hits').textContent = list.length === V.length
      ? V.length + ' videos'
      : list.length + ' / ' + V.length;
  }

  function showBrowse() {
    $('#watch').hidden = true;
    $('#browse').hidden = false;
    stopVideo();
    renderGrid();
    window.scrollTo(0, state.scrollY || 0);
    document.title = (M.title || 'Offline Archive');
  }

  /* ---------------- watch ---------------- */
  let curId = null;
  const vid = () => $('#vid');

  function stopVideo() {
    const v = vid();
    if (!v) return;
    try { v.pause(); } catch (e) {}
    v.removeAttribute('src');
    while (v.firstChild) v.removeChild(v.firstChild);
    v.load();
  }

  function showWatch(id) {
    const v = byId.get(id);
    if (!v) { location.hash = '#/'; return; }

    if ($('#browse').hidden === false) state.scrollY = window.pageYOffset;

    $('#browse').hidden = true;
    $('#watch').hidden = false;
    curId = id;

    const player = vid();
    player.poster = v.thumb || '';
    player.src = v.src;

    const tracks = (v.subTracks && v.subTracks.length)
      ? v.subTracks
      : (v.subs || []).map(l => ({ lang: l, label: l.toUpperCase(), file: 'subs/' + v.id + '.' + l + '.vtt' }));
    if (tracks.length) {
      let defIdx = tracks.findIndex(t => t.lang === 'en' || t.lang === 'id');
      if (defIdx < 0) defIdx = 0;
      tracks.forEach((t, idx) => {
        const track = document.createElement('track');
        track.kind = 'captions';
        track.label = t.label || t.lang.toUpperCase();
        track.srclang = t.lang;
        track.src = t.file;
        if (idx === defIdx) track.default = true;
        player.appendChild(track);
      });
    }

    $('#wtitle').textContent = v.title;

    const meta = [];
    if (v.date) meta.push(fmtDate(v.date));
    if (v.dur) meta.push(fmtDur(v.dur));
    if (v.views) meta.push(fmtViews(v.views) + ' views');
    meta.push(fmtSize(v.size));
    if (v.subs && v.subs.length) meta.push('CC ' + v.subs.join(' / ').toUpperCase());
    $('#wmeta').innerHTML = meta.map((m, i) =>
      i === meta.length - 1 && v.subs.length ? '<span>' + esc(m) + '</span>'
        : '<span>' + esc(m) + '</span>').join('');

    const tw = $('#wtags');
    tw.innerHTML = '';
    v.tags.forEach(t => {
      const b = el('button', 'chip', esc(t));
      b.type = 'button';
      b.addEventListener('click', () => {
        state.cat = t;
        sessionStorage.setItem('tocat', state.cat);
        location.hash = '#/';
        renderChips();
      });
      tw.appendChild(b);
    });

    document.getElementById('offlineComments')?.remove();
    if (v.commentCount) {
      const section=document.createElement('section'); section.id='offlineComments';
      section.className='offline-comments';
      const heading=document.createElement('h2');heading.textContent='Top comments ('+v.commentCount+')';
      const contents=document.createElement('div');contents.className='offline-comment-list';
      const fallback=document.createElement('a');fallback.href='v/'+encodeURIComponent(v.id)+'.html#comments';
      fallback.textContent='Open searchable comments page';
      section.append(heading,contents,fallback);
      $('.player-column').append(section);
      if(v.commentFile) {
        const status=document.createElement('p');status.textContent='Loading offline comments…';contents.append(status);
        fetch(v.commentFile).then(r=>{if(!r.ok)throw Error('Unavailable');return r.json()}).then(rows=>{
          if(!section.isConnected)return;
          contents.replaceChildren();
          for(const c of rows.slice(0,100)){
            const article=document.createElement('article'),author=document.createElement('b'),text=document.createElement('p');
            author.textContent=c.author||'Viewer';text.textContent=c.text||'';
            article.append(author,text);contents.append(article);
          }
        }).catch(()=>{if(section.isConnected)status.textContent='Comments are available on the searchable page.';});
      }
    }
    const desc = $('#wdesc');
    if (v.desc) { desc.hidden = false; desc.textContent = v.desc; }
    else desc.hidden = true;

    renderRelated(v);

    window.scrollTo(0, 0);
    document.title = v.title + ' · ' + (M.title || '');
    try { player.play().catch(() => {}); } catch (e) {}
  }

  function renderRelated(v) {
    const row = $('#related');
    row.innerHTML = '';
    const primary = v.tags[0];
    let pick = V.filter(x => x.id !== v.id && primary && x.tags.indexOf(primary) !== -1);
    if (pick.length < 8) {
      const extra = V.filter(x => x.id !== v.id && pick.indexOf(x) === -1);
      pick = pick.concat(extra);
    }
    pick.slice(0, 10).forEach(x => row.appendChild(card(x, [], true)));
  }

  /* ---------------- router ---------------- */
  function route() {
    const w = location.hash.match(/^#\/watch\/(.+)$/);
    if (w) { showWatch(decodeURIComponent(w[1])); return; }
    const s = location.hash.match(/^#\/q\/(.*)$/);
    if (s) {
      state.q = decodeURIComponent(s[1]);
      q.value = state.q;
      sessionStorage.setItem('toq', state.q);
    }
    showBrowse();
  }

  /* ---------------- events ---------------- */
  const q = $('#q');
  q.value = state.q;

  let t;
  q.addEventListener('input', () => {
    clearTimeout(t);
    t = setTimeout(() => {
      state.q = q.value;
      sessionStorage.setItem('toq', state.q);
      renderGrid();
    }, 130);
  });

  $('#searchform').addEventListener('submit', e => {
    e.preventDefault();
    state.q = q.value;
    sessionStorage.setItem('toq', state.q);
    const target = state.q.trim() ? '#/q/' + encodeURIComponent(state.q.trim()) : '#/';
    if (location.hash !== target) location.hash = target;
    else { renderGrid(); window.scrollTo(0, 0); }
  });

  $('#back').addEventListener('click', () => {
    if (history.length > 1) history.back();
    else location.hash = '#/';
  });

  document.addEventListener('keydown', e => {
    if (e.key === '/' && document.activeElement !== q) {
      e.preventDefault();
      q.focus();
      q.select();
    } else if (e.key === 'Escape') {
      if (document.activeElement === q) { q.blur(); }
      else if (!$('#watch').hidden) { location.hash = '#/'; }
    }
  });

  window.addEventListener('hashchange', route);

  /* ---------------- boot ---------------- */
  const brand = document.getElementById('brand');
  const brandsub = document.getElementById('brandsub');
  if (brand && M.title) brand.textContent = M.title;
  if (brandsub && M.channel) brandsub.textContent = M.channel;
  const totalMB = V.reduce((s, v) => s + v.size, 0) / 1048576;
  const foot = $('#foot');
  if (foot) foot.textContent = V.length + ' videos · ' + totalMB.toFixed(0) + ' MB · ' +
    V.filter(v => v.subs && v.subs.length).length + ' with captions';

  renderChips();
  renderGrid();
  route();
})();