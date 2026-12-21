/* Lilith Offline ZIM Player — Static, zero dependencies, ZIM-safe */
(function () {
  'use strict';
  const M = window.MANIFEST;
  if (!M) { document.body.innerHTML = '<p style="padding:40px">data.js missing.</p>'; return; }

  const V = M.videos || [];
  const byId = new Map(V.map(v => [v.id, v]));
  const CHIPS = ['All'].concat(M.chipOrder || []);
  const state = {
    q: sessionStorage.getItem('lilith_q') || '',
    cat: sessionStorage.getItem('lilith_cat') || 'All',
    scrollY: 0,
  };

  const $ = s => document.querySelector(s);
  const el = (tag, cls, html) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  };
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  function fmtDur(sec) {
    if (!sec) return '';
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h > 0 ? `${h}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}` : `${m}:${String(s).padStart(2,'0')}`;
  }
  function fmtDate(d) {
    if (!d || d.length !== 8) return '';
    return MONTHS[+d.slice(4,6) - 1] + ' ' + (+d.slice(6,8)) + ', ' + d.slice(0,4);
  }
  function fmtViews(n) { return n ? Number(n).toLocaleString('en-US') + ' views' : ''; }
  function fmtSize(b) { return b ? (b / 1048576).toFixed(1) + ' MB' : ''; }
  function tokens(q) { return q.toLowerCase().replace(/[’‘]/g, "'").trim().split(/\s+/).filter(Boolean); }
  function haystack(v) {
    return (v.title + ' ' + (v.desc || '') + ' ' + (v.channel || '') + ' ' + (v.tags || []).join(' ') + ' ' + v.id)
      .toLowerCase().replace(/[’‘]/g, "'");
  }
  function highlight(text, toks) {
    if (!toks.length) return esc(text);
    const re = new RegExp('(' + toks.map(s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')', 'ig');
    let out = '', last = 0, m;
    while ((m = re.exec(text)) !== null) {
      out += esc(text.slice(last, m.index)) + '<mark>' + esc(m[0]) + '</mark>';
      last = m.index + m[0].length;
      if (m[0].length === 0) re.lastIndex++;
    }
    return out + esc(text.slice(last));
  }

  function filtered() {
    const toks = tokens(state.q);
    return V.filter(v => {
      if (state.cat !== 'All' && (v.tags || []).indexOf(state.cat) === -1) return false;
      if (!toks.length) return true;
      const h = haystack(v);
      return toks.every(t => h.indexOf(t) !== -1);
    });
  }

  function renderChips() {
    const wrap = $('#chips');
    if (!wrap) return;
    wrap.innerHTML = '';
    if (CHIPS.length <= 1) return;
    CHIPS.forEach(name => {
      const b = el('button', 'chip', esc(name));
      b.type = 'button';
      b.setAttribute('aria-pressed', String(state.cat === name));
      b.onclick = () => {
        state.cat = (state.cat === name && name !== 'All') ? 'All' : name;
        sessionStorage.setItem('lilith_cat', state.cat);
        if (!$('#watch').hidden) location.hash = '#/';
        renderChips();
        renderGrid();
      };
      wrap.appendChild(b);
    });
  }

  function makeCard(v, toks) {
    const a = el('a', 'card');
    a.href = '#/watch/' + encodeURIComponent(v.id);
    const th = el('div', 'thumb');
    if (v.thumb) {
      const img = document.createElement('img');
      img.src = v.thumb; img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
      th.appendChild(img);
    }
    if (v.subs && v.subs.length) th.appendChild(el('div', 'cc', 'CC'));
    if (v.dur) th.appendChild(el('div', 'dur', fmtDur(v.dur)));
    a.appendChild(th);

    const body = el('div', 'cbody');
    body.appendChild(el('h3', null, highlight(v.title || v.id, toks)));
    const bits = [];
    if (v.channel || M.channel) bits.push(v.channel || M.channel);
    if (v.views) bits.push(fmtViews(v.views));
    if (v.date) bits.push(fmtDate(v.date));
    if (v.tags && v.tags.length) bits.push(v.tags[0]);
    body.appendChild(el('div', 'sub', esc(bits.join(' · '))));
    a.appendChild(body);
    return a;
  }

  function renderGrid() {
    const toks = tokens(state.q);
    const list = filtered();
    const grid = $('#grid');
    const empty = $('#empty');
    grid.innerHTML = '';
    list.forEach(v => grid.appendChild(makeCard(v, toks)));
    if (!list.length) {
      empty.hidden = false;
      empty.innerHTML = 'No videos match <b>' + esc(state.q) + '</b>' + (state.cat !== 'All' ? ' in <b>' + esc(state.cat) + '</b>' : '') + '.';
    } else empty.hidden = true;
    const hits = $('#hits');
    if (hits) hits.textContent = list.length === V.length ? V.length + ' videos' : list.length + ' / ' + V.length;
  }

  function stopVideo() {
    const v = $('#vid');
    if (!v) return;
    try { v.pause(); } catch (e) {}
    v.removeAttribute('src');
    while (v.firstChild) v.removeChild(v.firstChild);
    v.load();
  }

  function showBrowse() {
    $('#watch').hidden = true;
    $('#browse').hidden = false;
    stopVideo();
    renderGrid();
    window.scrollTo(0, state.scrollY || 0);
    document.title = M.title || 'Offline Archive';
  }

  function showWatch(id) {
    const v = byId.get(id);
    if (!v) { location.hash = '#/'; return; }
    if (!$('#browse').hidden) state.scrollY = window.pageYOffset;
    $('#browse').hidden = true;
    $('#watch').hidden = false;

    const player = $('#vid');
    stopVideo();
    player.poster = v.thumb || '';
    player.src = v.src;
    const tracks = (v.subTracks && v.subTracks.length)
      ? v.subTracks
      : (v.subs || []).map(l => ({ lang: l, label: l.toUpperCase(), file: 'subs/' + v.id + '.' + l + '.vtt' }));
    if (tracks.length) {
      let defIdx = tracks.findIndex(t => t.lang === 'en' || t.lang === 'id');
      if (defIdx < 0) defIdx = 0;
      tracks.forEach((t, idx) => {
        const tr = document.createElement('track');
        tr.kind = 'captions'; tr.label = t.label || t.lang.toUpperCase(); tr.srclang = t.lang;
        tr.src = t.file; if (idx === defIdx) tr.default = true;
        player.appendChild(tr);
      });
    }

    $('#wtitle').textContent = v.title || v.id;
    const ch = v.channel || M.channel || M.title || 'Offline Archive';
    if ($('#wchannel')) $('#wchannel').textContent = ch;
    if ($('#wavatar')) $('#wavatar').textContent = (ch[0] || 'A').toUpperCase();

    const meta = [];
    if (v.views) meta.push(fmtViews(v.views));
    if (v.date) meta.push(fmtDate(v.date));
    if (v.dur) meta.push(fmtDur(v.dur));
    if (v.size) meta.push(fmtSize(v.size));
    if (v.subs && v.subs.length) meta.push('CC: ' + v.subs.join(', ').toUpperCase());
    if ($('#wmeta')) $('#wmeta').textContent = meta.join(' · ');
    if ($('#wstats')) $('#wstats').textContent = meta.join('  •  ') + '  •  ID: ' + v.id;

    const tw = $('#wtags');
    if (tw) {
      tw.innerHTML = '';
      (v.tags || []).forEach(t => {
        const b = el('button', 'chip', esc(t));
        b.type = 'button';
        b.onclick = () => {
          state.cat = t; sessionStorage.setItem('lilith_cat', state.cat);
          location.hash = '#/'; renderChips();
        };
        tw.appendChild(b);
      });
    }

    document.getElementById('offlineComments')?.remove();
    if (v.commentCount) {
      const section=document.createElement('section'); section.id='offlineComments';
      section.className='offline-comments';
      const heading=document.createElement('h2');heading.textContent='Top comments ('+v.commentCount+')';
      const contents=document.createElement('div');contents.className='offline-comment-list';
      const fallback=document.createElement('a');fallback.href='v/'+encodeURIComponent(v.id)+'.html#comments';
      fallback.textContent='Open searchable comments page';
      section.append(heading,contents,fallback);
      ($('#wdescBox') || $('#wdesc')).after(section);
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
    const descEl = $('#wdesc');
    const descBox = $('#wdescBox');
    if (v.desc) {
      if (descBox) descBox.hidden = false;
      descEl.hidden = false;
      descEl.textContent = v.desc;
    } else {
      descEl.hidden = true;
      if (descBox && !$('#wstats')) descBox.hidden = true;
    }

    const rel = $('#related');
    if (rel) {
      rel.innerHTML = '';
      const pri = (v.tags || [])[0];
      let pick = V.filter(x => x.id !== v.id && pri && (x.tags || []).indexOf(pri) !== -1);
      if (pick.length < 10) pick = pick.concat(V.filter(x => x.id !== v.id && pick.indexOf(x) === -1));
      pick.slice(0, 12).forEach(x => rel.appendChild(makeCard(x, [])));
    }

    window.scrollTo(0, 0);
    document.title = (v.title || v.id) + ' · ' + (M.title || '');
    try { player.play().catch(() => {}); } catch (e) {}
  }

  function route() {
    const w = location.hash.match(/^#\/watch\/(.+)$/);
    if (w) { showWatch(decodeURIComponent(w[1])); return; }
    const s = location.hash.match(/^#\/q\/(.*)$/);
    if (s) { state.q = decodeURIComponent(s[1]); $('#q').value = state.q; sessionStorage.setItem('lilith_q', state.q); }
    showBrowse();
  }

  const q = $('#q');
  q.value = state.q;
  let tm;
  q.addEventListener('input', () => {
    clearTimeout(tm);
    tm = setTimeout(() => {
      state.q = q.value; sessionStorage.setItem('lilith_q', state.q);
      if (!$('#watch').hidden) location.hash = '#/';
      else renderGrid();
    }, 120);
  });
  $('#searchform').addEventListener('submit', e => {
    e.preventDefault();
    state.q = q.value; sessionStorage.setItem('lilith_q', state.q);
    const target = state.q.trim() ? '#/q/' + encodeURIComponent(state.q.trim()) : '#/';
    if (location.hash !== target) location.hash = target; else renderGrid();
  });
  $('#back').addEventListener('click', () => { location.hash = '#/'; });
  document.addEventListener('keydown', e => {
    if (e.key === '/' && document.activeElement !== q) { e.preventDefault(); q.focus(); q.select(); }
    else if (e.key === 'Escape') {
      if (document.activeElement === q) q.blur();
      else if (!$('#watch').hidden) location.hash = '#/';
    }
  });
  window.addEventListener('hashchange', route);

  if ($('#brand') && M.title) $('#brand').textContent = M.title;
  if ($('#brandsub') && M.channel) $('#brandsub').textContent = M.channel;
  const totalMB = V.reduce((s, v) => s + (v.size || 0), 0) / 1048576;
  if ($('#foot')) $('#foot').textContent = V.length + ' videos · ' + totalMB.toFixed(0) + ' MB · ' + V.filter(v => v.subs && v.subs.length).length + ' with captions';

  renderChips();
  renderGrid();
  route();
})();
