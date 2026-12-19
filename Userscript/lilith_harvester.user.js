// ==UserScript==
// @name         Lilith YouTube Link Harvester
// @namespace    https://lilith.local/harvester
// @version      1.2.2
// @description  Injects Add Video / Playlist grab bar directly below titles on YouTube Home, Search, Channel, Video, Playlist, and Shorts cards (playlists ask: parse all or first video). Trusted-Types-safe, multi-tab resilient, duplicate-free, exports JSON/CSV for Lilith ZIM Studio.
// @author       Lilith
// @match        https://www.youtube.com/*
// @match        https://youtube.com/*
// @match        https://m.youtube.com/*
// @match        https://youtu.be/*
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_addValueChangeListener
// @grant        GM_setClipboard
// @grant        GM_registerMenuCommand
// @noframes
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  // Skip embedded frames & prevent duplicate injection
  if (window.top !== window.self) return;
  if (document.getElementById('lilith-harvester-host')) return;

  const STORAGE_KEY = 'lilith_harvester_items_v1';
  const SETTINGS_KEY = 'lilith_harvester_settings_v1';
  const DEFAULT_SETTINGS = {
    open: false,
    pageButtons: true,
    rightClickGrab: false,
    hoverButton: true,
    savedBadges: true,
    copyCapture: true,
    activeTag: '',
    fabRight: 18,
    fabBottom: 18,
  };

  /* ==================== Storage (GM + localStorage Sync) ==================== */
  const hasGM = typeof GM_getValue === 'function' && typeof GM_setValue === 'function';

  function loadJSON(key, fallback) {
    try {
      let raw = hasGM ? GM_getValue(key, null) : null;
      if (raw == null) raw = localStorage.getItem(key);
      if (!raw) return fallback;
      return typeof raw === 'string' ? JSON.parse(raw) : raw;
    } catch (e) {
      return fallback;
    }
  }

  function saveJSON(key, val) {
    const str = JSON.stringify(val);
    try { localStorage.setItem(key, str); } catch (e) {}
    if (hasGM) {
      try { GM_setValue(key, str); } catch (e) {}
    }
  }

  let ITEMS = loadJSON(STORAGE_KEY, []);
  if (!Array.isArray(ITEMS)) ITEMS = [];
  let SETTINGS = Object.assign({}, DEFAULT_SETTINGS, loadJSON(SETTINGS_KEY, {}));
  let UNDO_SNAPSHOT = null;

  if (typeof GM_addValueChangeListener === 'function') {
    GM_addValueChangeListener(STORAGE_KEY, (_n, _o, newVal, remote) => {
      if (!remote) return;
      try {
        const parsed = typeof newVal === 'string' ? JSON.parse(newVal) : newVal;
        if (Array.isArray(parsed)) { ITEMS = parsed; renderAll(); refreshPageBadges(); }
      } catch (e) {}
    });
    GM_addValueChangeListener(SETTINGS_KEY, (_n, _o, newVal, remote) => {
      if (!remote) return;
      try {
        const parsed = typeof newVal === 'string' ? JSON.parse(newVal) : newVal;
        if (parsed && typeof parsed === 'object') {
          SETTINGS = Object.assign({}, DEFAULT_SETTINGS, parsed);
          syncSettingsUI();
          refreshPageBadges();
        }
      } catch (e) {}
    });
  }
  window.addEventListener('storage', e => {
    if (e.key === STORAGE_KEY && e.newValue) {
      try { ITEMS = JSON.parse(e.newValue); renderAll(); refreshPageBadges(); } catch (err) {}
    }
  });

  function persistItems() { saveJSON(STORAGE_KEY, ITEMS); }
  function persistSettings() { saveJSON(SETTINGS_KEY, SETTINGS); }

  /* ==================== Trusted-Types-Safe DOM Helper ==================== */
  // Zero innerHTML usage anywhere — 100% compatible with YouTube's Trusted Types CSP!
  function h(tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === 'className') node.className = v;
        else if (k === 'style' && typeof v === 'string') node.style.cssText = v;
        else if (k === 'text') node.textContent = v;
        else if (k === 'checked') node.checked = !!v;
        else if (k === 'value') node.value = v;
        else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
        else node.setAttribute(k, v === true ? '' : String(v));
      }
    }
    for (const ch of children.flat()) {
      if (ch === null || ch === undefined || ch === false) continue;
      node.appendChild(typeof ch === 'string' || typeof ch === 'number'
        ? document.createTextNode(String(ch))
        : ch);
    }
    return node;
  }

  /* ==================== YouTube Parsing (2026 ViewModel + Classic Selectors) ==================== */
  const YT_ID_RE = /^[A-Za-z0-9_-]{11}$/;
  const YT_PATTERNS = [
    /(?:youtube\.com\/watch\?(?:.*&)?v=)([A-Za-z0-9_-]{11})/,
    /(?:youtu\.be\/)([A-Za-z0-9_-]{11})/,
    /(?:youtube\.com\/shorts\/)([A-Za-z0-9_-]{11})/,
    /(?:youtube\.com\/embed\/)([A-Za-z0-9_-]{11})/,
    /(?:youtube\.com\/live\/)([A-Za-z0-9_-]{11})/,
  ];

  function extractId(raw) {
    if (!raw) return null;
    const s = String(raw).trim();
    if (YT_ID_RE.test(s)) return s;
    for (const re of YT_PATTERNS) {
      const m = s.match(re);
      if (m) return m[1];
    }
    return null;
  }

  function extractListId(raw) {
    if (!raw) return null;
    try {
      const u = new URL(String(raw), location.origin);
      const list = u.searchParams.get('list');
      if (list && /^[A-Za-z0-9_-]{8,}$/.test(list)) return list;
    } catch (e) {
      const m = String(raw).match(/[?&]list=([A-Za-z0-9_-]{8,})/);
      if (m) return m[1];
    }
    return null;
  }

  function isPlaylistPath(raw) {
    try {
      return new URL(String(raw), location.origin).pathname === '/playlist';
    } catch (e) {
      return /\/playlist\?/.test(String(raw || ''));
    }
  }

  function parseDurStr(str) {
    if (!str) return null;
    const clean = String(str).trim();
    const m = clean.match(/^(\d+):(\d{2})(?::(\d{2}))?$/);
    if (!m) return null;
    if (m[3] !== undefined) return (+m[1]) * 3600 + (+m[2]) * 60 + (+m[3]);
    return (+m[1]) * 60 + (+m[2]);
  }

  function fmtDur(sec) {
    if (sec == null || isNaN(sec)) return '—';
    sec = Math.max(0, Math.round(Number(sec)));
    const hVal = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return hVal > 0
      ? `${hVal}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
      : `${m}:${String(s).padStart(2, '0')}`;
  }

  const CARD_SELECTOR = [
    'yt-lockup-view-model',
    'ytm-shorts-lockup-view-model-v2',
    'ytm-shorts-lockup-view-model',
    'ytd-rich-item-renderer',
    'ytd-video-renderer',
    'ytd-grid-video-renderer',
    'ytd-compact-video-renderer',
    'ytd-playlist-video-renderer',
    'ytd-playlist-panel-video-renderer',
    'ytd-reel-item-renderer',
  ].join(',');

  const PLAYLIST_CARD_SELECTOR = [
    'ytd-playlist-renderer',
    'ytd-grid-playlist-renderer',
    'ytd-compact-playlist-renderer',
    'ytd-radio-renderer',
  ].join(',');

  const ALL_CARD_SELECTOR = CARD_SELECTOR + ',' + PLAYLIST_CARD_SELECTOR;

  function isAdCard(card) {
    if (!card) return false;
    return Boolean(
      card.querySelector('feed-ad-metadata-view-model, ad-avatar-view-model, ytd-ad-slot-renderer, ad-badge-view-model') ||
      card.closest('ytd-ad-slot-renderer')
    );
  }

  function extractPlaylistCardInfo(card) {
    if (!card || isAdCard(card)) return null;
    const isExplicitPlaylistCard = card.matches && card.matches(PLAYLIST_CARD_SELECTOR);
    const playlistLink = card.querySelector('a[href*="/playlist?list="]');
    const watchListLink = isExplicitPlaylistCard ? card.querySelector('a[href*="list="]') : null;
    const link = playlistLink || watchListLink;
    if (!link) return null;

    const href = link.href || link.getAttribute('href') || '';
    const fullHref = href.startsWith('/') ? (location.origin + href) : href;
    const listId = extractListId(fullHref);
    if (!listId) return null;

    // Extract title
    const tEl = card.querySelector(
      'h3.ytLockupMetadataViewModelHeadingReset[title], a.ytLockupMetadataViewModelTitle span, #video-title, h3 a[title], h3'
    );
    let title = (tEl?.getAttribute?.('title') || tEl?.textContent || '').replace(/\s+/g, ' ').trim();
    if (!title) title = (link.getAttribute('title') || link.getAttribute('aria-label') || link.textContent || '').replace(/\s+/g, ' ').trim();
    if (title.length > 150) title = title.slice(0, 150).trim();

    const cEl = card.querySelector(
      'yt-content-metadata-view-model .ytContentMetadataViewModelMetadataText a, ytd-channel-name #text, #channel-name #text, #byline-container a'
    );
    const channel = (cEl?.textContent || '').replace(/\s+/g, ' ').trim();

    // First video link if card itself links to /watch?v=...&list=...
    const watchAnchor = card.querySelector('a[href*="/watch?v="]');
    const firstVideoId = watchAnchor ? extractId(watchAnchor.href || watchAnchor.getAttribute('href')) : null;

    return {
      listId,
      url: `https://www.youtube.com/playlist?list=${listId}`,
      title: title || `Playlist ${listId}`,
      channel,
      firstVideoId,
    };
  }

  function extractPlaylistPageTitle(listId) {
    const el = document.querySelector(
      'ytd-playlist-header-renderer #text, yt-page-header-view-model h1, h1.ytd-playlist-header-renderer, ytd-playlist-panel-renderer #title a, ytd-playlist-panel-renderer h3 a, meta[property="og:title"]'
    );
    const t = (el?.content || el?.textContent || '').replace(/\s+/g, ' ').trim();
    if (t) return t;
    const docT = document.title.replace(/ - YouTube$/, '').trim();
    return docT || `Playlist ${listId}`;
  }

  function extractPlaylistFromDom(listId) {
    const curListId = extractListId(location.href);
    const isPlaylistPage = location.pathname === '/playlist' && curListId === listId;
    const isWatchListPage = location.pathname === '/watch' && curListId === listId;
    if (!isPlaylistPage && !isWatchListPage) return [];

    const selector = isPlaylistPage
      ? 'ytd-playlist-video-renderer'
      : 'ytd-playlist-panel-renderer ytd-playlist-panel-video-renderer';
    const seen = new Set();
    const out = [];
    for (const row of document.querySelectorAll(selector)) {
      const entry = extractFromCard(row);
      if (entry && !seen.has(entry.id)) {
        seen.add(entry.id);
        out.push(entry);
      }
    }
    return out;
  }

  function extractBalancedJson(source, startIdx) {
    let i = startIdx;
    while (i < source.length && source[i] !== '{') i++;
    if (i >= source.length) return null;
    let depth = 0, inStr = false, esc = false;
    const begin = i;
    for (; i < source.length; i++) {
      const ch = source[i];
      if (inStr) {
        if (esc) esc = false;
        else if (ch === '\\') esc = true;
        else if (ch === '"') inStr = false;
      } else {
        if (ch === '"') inStr = true;
        else if (ch === '{') depth++;
        else if (ch === '}') {
          depth--;
          if (depth === 0) return source.slice(begin, i + 1);
        }
      }
    }
    return null;
  }

  function textFromYtObj(obj) {
    if (!obj) return '';
    if (typeof obj === 'string') return obj.trim();
    if (typeof obj.simpleText === 'string') return obj.simpleText.trim();
    if (Array.isArray(obj.runs)) return obj.runs.map(r => r?.text || '').join('').trim();
    return '';
  }

  function parsePlaylistFromHtml(html, listId) {
    const markers = ['var ytInitialData = ', 'window["ytInitialData"] = ', 'ytInitialData = '];
    let jsonStr = null;
    for (const mk of markers) {
      const idx = html.indexOf(mk);
      if (idx !== -1) {
        jsonStr = extractBalancedJson(html, idx + mk.length);
        if (jsonStr) break;
      }
    }
    if (!jsonStr) return { title: '', channel: '', videos: [] };

    let data;
    try {
      data = JSON.parse(jsonStr);
    } catch (e) {
      return { title: '', channel: '', videos: [] };
    }

    const title = data?.metadata?.playlistMetadataRenderer?.title ||
      textFromYtObj(data?.header?.playlistHeaderRenderer?.title) ||
      data?.header?.pageHeaderRenderer?.pageTitle || '';
    const channel = textFromYtObj(data?.header?.playlistHeaderRenderer?.ownerText) || '';

    const videos = [];
    const seen = new Set();
    const stack = [data];
    while (stack.length) {
      const node = stack.pop();
      if (!node || typeof node !== 'object') continue;
      if (node.playlistVideoRenderer && node.playlistVideoRenderer.videoId) {
        const vr = node.playlistVideoRenderer;
        const vid = String(vr.videoId);
        if (YT_ID_RE.test(vid) && !seen.has(vid)) {
          seen.add(vid);
          const vTitle = textFromYtObj(vr.title);
          const vChannel = textFromYtObj(vr.shortBylineText) || channel;
          const dur = vr.lengthSeconds != null && !isNaN(Number(vr.lengthSeconds))
            ? Number(vr.lengthSeconds)
            : parseDurStr(textFromYtObj(vr.lengthText));
          videos.push({
            id: vid,
            url: `https://www.youtube.com/watch?v=${vid}`,
            title: vTitle,
            channel: vChannel,
            duration: dur,
            isShort: false,
            tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [],
            selected: true,
            addedAt: Date.now(),
          });
        }
        continue;
      }
      if (Array.isArray(node)) {
        for (let i = node.length - 1; i >= 0; i--) stack.push(node[i]);
      } else {
        const vals = Object.values(node);
        for (let i = vals.length - 1; i >= 0; i--) stack.push(vals[i]);
      }
    }
    return { title, channel, videos };
  }

  async function fetchPlaylistVideos(info) {
    const domVideos = extractPlaylistFromDom(info.listId);
    if (domVideos.length) {
      return {
        title: info.title || extractPlaylistPageTitle(info.listId),
        channel: info.channel || '',
        videos: domVideos,
        source: 'dom',
      };
    }
    const resp = await fetch(`https://www.youtube.com/playlist?list=${encodeURIComponent(info.listId)}`, {
      credentials: 'same-origin',
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const html = await resp.text();
    const parsed = parsePlaylistFromHtml(html, info.listId);
    return {
      title: parsed.title || info.title || `Playlist ${info.listId}`,
      channel: parsed.channel || info.channel || '',
      videos: parsed.videos,
      source: 'fetch',
    };
  }

  function extractFromCard(el, fallbackHref) {
    const card = el?.closest ? el.closest(CARD_SELECTOR) : null;
    if (card && isAdCard(card)) return null;

    const link = (el?.closest && el.closest('a[href]')) ||
      card?.querySelector(
        'a.ytLockupMetadataViewModelTitle[href], a.ytLockupViewModelContentImage[href], a.shortsLockupViewModelHostEndpoint[href], a#video-title[href], a#video-title-link[href], a#thumbnail[href], a[href*="/watch?v="], a[href*="/shorts/"]'
      );
    const href = (link && (link.href || link.getAttribute('href'))) || fallbackHref || '';
    const fullHref = href.startsWith('/') ? (location.origin + href) : href;
    const id = extractId(fullHref);
    if (!id) return null;

    const isShort = fullHref.includes('/shorts/');
    let title = '';
    let channel = '';
    let duration = null;

    if (card) {
      // 2026 YouTube ViewModel + Classic selectors
      const tEl = card.querySelector(
        'h3.ytLockupMetadataViewModelHeadingReset[title], a.ytLockupMetadataViewModelTitle span, h3.shortsLockupViewModelHostMetadataTitle a, #video-title, a#video-title-link, h3 a[title], h3'
      );
      title = (tEl?.getAttribute?.('title') || tEl?.textContent || '').replace(/\s+/g, ' ').trim();

      const cEl = card.querySelector(
        'yt-content-metadata-view-model .ytContentMetadataViewModelMetadataText a, yt-content-metadata-view-model .ytContentMetadataViewModelMetadataText, ytd-channel-name #text, #channel-name #text, #byline-container a'
      );
      channel = (cEl?.textContent || '').replace(/\s+/g, ' ').trim();

      const dEl = card.querySelector(
        'badge-shape .ytBadgeShapeText, ytd-thumbnail-overlay-time-status-renderer #text, badge-shape .badge-shape-wiz__text, .yt-badge-shape__text'
      );
      duration = parseDurStr(dEl?.textContent || '');
    }

    if (!title && link) {
      title = (link.getAttribute('title') || link.getAttribute('aria-label') || link.textContent || '').replace(/\s+/g, ' ').trim();
    }
    if (title.length > 150) title = title.slice(0, 150).trim();

    return {
      id,
      url: isShort ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
      title,
      channel,
      duration,
      isShort,
      tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [],
      selected: true,
      addedAt: Date.now(),
    };
  }

  function extractCurrentVideo() {
    const id = extractId(location.href);
    if (!id) return null;
    const isShort = location.pathname.startsWith('/shorts/');
    const titleEl = document.querySelector(
      'ytd-watch-metadata h1 yt-formatted-string, h1.ytd-watch-metadata, ytd-reel-video-renderer[is-active] h2, meta[name="title"]'
    );
    const title = (titleEl?.content || titleEl?.textContent || document.title.replace(/ - YouTube$/, '')).replace(/\s+/g, ' ').trim();
    const chanEl = document.querySelector(
      'ytd-watch-metadata ytd-channel-name a, ytd-reel-video-renderer[is-active] ytd-channel-name a'
    );
    const channel = (chanEl?.textContent || '').replace(/\s+/g, ' ').trim();
    const vidEl = document.querySelector('video.html5-main-video, video');
    const duration = vidEl && isFinite(vidEl.duration) && vidEl.duration > 0 ? Math.round(vidEl.duration) : null;

    return {
      id,
      url: isShort ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
      title,
      channel,
      duration,
      isShort,
      tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [],
      selected: true,
      addedAt: Date.now(),
    };
  }

  /* ==================== Core Item Operations ==================== */
  function hasId(id) { return ITEMS.some(x => x.id === id); }

  function addItem(entry, opts = {}) {
    if (!entry || !entry.id) return { status: 'invalid' };
    const existing = ITEMS.find(x => x.id === entry.id);
    if (existing) {
      let enriched = false;
      if (!existing.title && entry.title) { existing.title = entry.title; enriched = true; }
      if (!existing.channel && entry.channel) { existing.channel = entry.channel; enriched = true; }
      if (existing.duration == null && entry.duration != null) { existing.duration = entry.duration; enriched = true; }
      if (enriched) { persistItems(); renderAll(); }
      if (!opts.silent) showToast(`Already in Lilith box: ${existing.title || existing.id}`, 'warn');
      return { status: 'duplicate', item: existing };
    }
    UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
    ITEMS.unshift(entry);
    persistItems();
    renderAll();
    refreshPageBadges();
    if (!opts.silent) showToast(`✓ Harvested: ${entry.title || entry.id}`, 'ok', true);
    return { status: 'added', item: entry };
  }

  function addMany(entries) {
    UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
    let added = 0, dupes = 0;
    const seen = new Set(ITEMS.map(x => x.id));
    for (const e of entries) {
      if (!e || !e.id) continue;
      if (seen.has(e.id)) { dupes++; continue; }
      seen.add(e.id);
      ITEMS.unshift(e);
      added++;
    }
    if (added > 0) { persistItems(); renderAll(); refreshPageBadges(); }
    showToast(`Harvested ${added} new` + (dupes ? ` (${dupes} duplicates skipped)` : ''), added ? 'ok' : 'warn', added > 0);
    return { added, dupes };
  }

  function undoLast() {
    if (!UNDO_SNAPSHOT) return;
    ITEMS = UNDO_SNAPSHOT;
    UNDO_SNAPSHOT = null;
    persistItems();
    renderAll();
    refreshPageBadges();
    showToast('Undid last change', 'info');
  }

  /* ==================== Pure-DOM Shadow UI (100% Trusted-Types-Safe) ==================== */
  const host = document.createElement('div');
  host.id = 'lilith-harvester-host';
  host.style.cssText = 'position:fixed;z-index:2147483640;top:0;left:0;width:0;height:0;pointer-events:none;';
  (document.body || document.documentElement).appendChild(host);
  const shadow = host.attachShadow({ mode: 'open' });

  const styleEl = document.createElement('style');
  styleEl.textContent = `
    :host { all: initial; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    * { box-sizing: border-box; }
    .fab {
      position: fixed; pointer-events: auto; user-select: none;
      display: flex; align-items: center; gap: 8px;
      padding: 9px 14px; border-radius: 999px;
      background: linear-gradient(135deg, #e14d7b, #7c6cf6);
      color: #fff; font-weight: 700; font-size: 13px; cursor: pointer;
      box-shadow: 0 8px 24px rgba(0,0,0,0.45);
      border: 1px solid rgba(255,255,255,0.25);
      transition: transform 0.14s, filter 0.14s;
    }
    .fab:hover { filter: brightness(1.08); transform: translateY(-1px); }
    .fab .cnt { background: rgba(0,0,0,0.32); padding: 2px 8px; border-radius: 99px; font-size: 12px; }

    .drawer {
      position: fixed; right: 18px; bottom: 68px; width: 455px; max-width: calc(100vw - 24px);
      height: 620px; max-height: calc(100vh - 96px);
      pointer-events: auto; display: flex; flex-direction: column;
      background: #12141c; color: #eef1f7; border: 1px solid #2b3146;
      border-radius: 14px; box-shadow: 0 18px 50px rgba(0,0,0,0.65); overflow: hidden;
    }
    .drawer.hidden { display: none; }

    .hdr {
      display: flex; align-items: center; justify-content: space-between; gap: 8px;
      padding: 11px 14px; background: #181b26; border-bottom: 1px solid #2b3146;
    }
    .hdr-brand { display: flex; align-items: center; gap: 8px; }
    .hdr-logo {
      width: 26px; height: 26px; border-radius: 7px;
      background: linear-gradient(135deg, #e14d7b, #7c6cf6);
      display: grid; place-items: center; font-weight: 800; font-size: 14px; color: #fff;
    }
    .hdr-title b { font-size: 14px; display: block; line-height: 1.1; }
    .hdr-title span { font-size: 11px; color: #8e97ad; }

    .bar {
      display: flex; gap: 6px; flex-wrap: wrap; padding: 8px 12px;
      background: #151822; border-bottom: 1px solid #262c3f; align-items: center;
    }
    .bar.compact { padding: 6px 12px; }

    input[type=text], input[type=search], select {
      background: #0b0d13; color: #eef1f7; border: 1px solid #2b3146;
      border-radius: 7px; padding: 6px 8px; font: 12.5px/1.3 inherit; outline: none;
    }
    input:focus, select:focus { border-color: #e14d7b; }

    button {
      font: 600 12px/1.2 inherit; border-radius: 7px; padding: 6px 10px;
      border: 1px solid #2f364d; background: #1e2333; color: #eef1f7;
      cursor: pointer; display: inline-flex; align-items: center; gap: 4px; white-space: nowrap;
    }
    button:hover { background: #293047; border-color: #414b6b; }
    .btn-pri { background: linear-gradient(135deg, #e14d7b, #c73869); border-color: transparent; color: #fff; }
    .btn-pri:hover { filter: brightness(1.08); }
    .btn-acc2 { background: #7c6cf6; border-color: transparent; color: #fff; }
    .btn-ok { background: #2ea862; border-color: transparent; color: #051d0e; }
    .btn-err { background: transparent; color: #ff7b72; border-color: rgba(255,123,114,0.35); }
    .btn-xs { padding: 4px 7px; font-size: 11px; }

    .list { flex: 1; overflow-y: auto; padding: 6px 10px; }
    .item {
      display: flex; align-items: flex-start; gap: 8px;
      padding: 8px; border: 1px solid #23283a; border-radius: 9px;
      background: #171a25; margin-bottom: 6px;
    }
    .item:hover { border-color: #394260; }
    .item-body { flex: 1; min-width: 0; }
    .item-t { font-size: 12.5px; font-weight: 600; color: #eef1f7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .item-t a { color: inherit; text-decoration: none; }
    .item-t a:hover { color: #e14d7b; }
    .item-meta { font-size: 11px; color: #8e97ad; margin-top: 2px; display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .chip {
      font-size: 10.5px; padding: 1px 6px; border-radius: 99px;
      background: rgba(124,108,246,0.18); color: #b5acff; border: 1px solid rgba(124,108,246,0.35); cursor: pointer;
    }
    .chip.short { background: rgba(225,77,123,0.16); color: #ff8fb1; border-color: rgba(225,77,123,0.35); }
    .chip.add { background: transparent; border-style: dashed; color: #8e97ad; }
    .empty { text-align: center; padding: 36px 16px; color: #7c859e; font-size: 12.5px; line-height: 1.6; }

    .settings-pane {
      padding: 10px 12px; background: #0e1017; border-bottom: 1px solid #262c3f;
      font-size: 12px; display: flex; flex-direction: column; gap: 7px;
    }
    .settings-pane.hidden { display: none; }
    .set-row label { display: flex; align-items: center; gap: 6px; cursor: pointer; color: #d5dceb; }

    .ftr {
      padding: 9px 12px; background: #181b26; border-top: 1px solid #2b3146;
      display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap;
    }
    .toasts {
      position: fixed; right: 18px; top: 18px; pointer-events: none;
      display: flex; flex-direction: column; gap: 6px; z-index: 2147483647;
    }
    .toast {
      pointer-events: auto; background: #1b1f2e; color: #eef1f7;
      border: 1px solid #353e59; border-left: 4px solid #e14d7b;
      border-radius: 9px; padding: 8px 12px; font-size: 12.5px;
      box-shadow: 0 10px 28px rgba(0,0,0,0.5); max-width: 340px;
      display: flex; align-items: center; justify-content: space-between; gap: 10px;
    }
    .toast.ok { border-left-color: #38c172; }
    .toast.warn { border-left-color: #f0a830; }
    .toast button { padding: 3px 7px; font-size: 11px; }

    .modal-bg {
      position: fixed; inset: 0; pointer-events: auto;
      background: rgba(5, 7, 12, 0.72); backdrop-filter: blur(4px);
      display: flex; align-items: center; justify-content: center;
      padding: 16px; z-index: 2147483646;
    }
    .modal-bg.hidden { display: none; }
    .modal {
      width: 420px; max-width: calc(100vw - 32px);
      background: #141722; color: #eef1f7;
      border: 1px solid #2e354d; border-radius: 14px;
      box-shadow: 0 22px 60px rgba(0,0,0,0.7);
      padding: 16px; display: flex; flex-direction: column; gap: 12px;
    }
    .modal-hdr { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
    .modal-hdr b { font-size: 15px; line-height: 1.25; }
    .modal-sub { font-size: 12.5px; color: #9aa3b8; line-height: 1.45; }
    .modal-tag-row { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #d5dceb; }
    .modal-tag-row input[type=text] { flex: 1; }
    .modal-actions { display: flex; flex-direction: column; gap: 8px; }
    .modal-actions button { justify-content: center; padding: 9px 12px; font-size: 13px; }
    .modal-footer { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  `;

  // Create all UI nodes cleanly via h()
  const toastsEl = h('div', { className: 'toasts' });
  const fabCnt = h('span', { className: 'cnt', text: '0' });
  const fab = h('div', { className: 'fab', title: 'Toggle Lilith Harvester (Alt+L) — Drag to reposition' },
    h('span', { text: 'L' }),
    h('span', { text: 'Lilith Box' }),
    fabCnt
  );

  const hdrStats = h('span', { text: '0 saved · 0 selected' });
  const optPageBtns = h('input', { type: 'checkbox', onchange: e => { SETTINGS.pageButtons = e.target.checked; persistSettings(); refreshPageBadges(); } });
  const optRightClick = h('input', { type: 'checkbox', onchange: e => { SETTINGS.rightClickGrab = e.target.checked; persistSettings(); } });
  const optCopy = h('input', { type: 'checkbox', onchange: e => { SETTINGS.copyCapture = e.target.checked; persistSettings(); } });
  const optHover = h('input', { type: 'checkbox', onchange: e => { SETTINGS.hoverButton = e.target.checked; persistSettings(); refreshPageBadges(); } });
  const optBadge = h('input', { type: 'checkbox', onchange: e => { SETTINGS.savedBadges = e.target.checked; persistSettings(); refreshPageBadges(); } });

  const settingsPane = h('div', { className: 'settings-pane hidden' },
    h('div', { className: 'set-row' }, h('label', null, optPageBtns, ' Inject "Add Video / Playlist" button on video, Shorts & playlist pages')),
    h('div', { className: 'set-row' }, h('label', null, optHover, ' Show "+ Add Video / + Playlist" button below card titles')),
    h('div', { className: 'set-row' }, h('label', null, optBadge, ' Show "✓ Added" badge on already-saved videos')),
    h('div', { className: 'set-row' }, h('label', null, optRightClick, ' Also auto-grab on Right-Click (optional)')),
    h('div', { className: 'set-row' }, h('label', null, optCopy, ' Auto-grab on Share Copy / Ctrl+C')),
    h('div', { style: 'color:#8e97ad;margin-top:2px', text: 'Shortcuts: Alt+L toggle UI · Alt+G grab current video' })
  );

  const activeTagInput = h('input', {
    type: 'text', placeholder: 'Auto-tag (e.g. Drinks)',
    style: 'flex:1;min-width:110px',
    title: 'Every newly harvested video gets this category tag automatically',
    oninput: e => { SETTINGS.activeTag = e.target.value.trim(); persistSettings(); }
  });

  const fQuery = h('input', { type: 'search', placeholder: 'Search title, ID, channel, tag…', style: 'flex:1;min-width:120px', oninput: () => renderAll() });
  const fType = h('select', { style: 'width:76px', onchange: () => renderAll() },
    h('option', { value: 'all', text: 'All' }),
    h('option', { value: 'video', text: 'Videos' }),
    h('option', { value: 'short', text: 'Shorts' })
  );
  const fCat = h('select', { style: 'width:105px', onchange: () => renderAll() });

  const importInput = h('input', {
    type: 'file', accept: '.json,.csv,.tsv,.txt', style: 'display:none',
    onchange: e => {
      const f = e.target.files[0];
      if (!f) return;
      const rd = new FileReader();
      rd.onload = () => importRawText(rd.result);
      rd.readAsText(f, 'utf-8');
      e.target.value = '';
    }
  });

  const listEl = h('div', { className: 'list' });
  const shownCnt = h('span', { style: 'font-size:11px;color:#8e97ad', text: '0 shown' });

  const drawer = h('div', { className: 'drawer hidden' },
    // Header
    h('div', { className: 'hdr' },
      h('div', { className: 'hdr-brand' },
        h('div', { className: 'hdr-logo', text: 'L' }),
        h('div', { className: 'hdr-title' }, h('b', { text: 'Lilith Link Harvester' }), hdrStats)
      ),
      h('div', { style: 'display:flex;gap:5px' },
        h('button', { type: 'button', className: 'btn-xs', title: 'Capture settings', text: '⚙', onclick: () => settingsPane.classList.toggle('hidden') }),
        h('button', { type: 'button', className: 'btn-xs', title: 'Hide panel (Alt+L)', text: '✕', onclick: () => setDrawerOpen(false) })
      )
    ),
    settingsPane,
    // Quick Capture Bar
    h('div', { className: 'bar' },
      h('button', { type: 'button', className: 'btn-pri btn-xs', title: 'Grab open video (Alt+G)', text: '+ Current', onclick: () => {
        const cur = extractCurrentVideo();
        if (!cur) return showToast('Open a YouTube video or Short first', 'warn');
        addItem(cur);
      }}),
      h('button', { type: 'button', className: 'btn-acc2 btn-xs', title: 'Harvest all visible video/Short cards on page', text: '+ All Visible', onclick: grabAllVisible }),
      h('button', { type: 'button', className: 'btn-xs', title: 'Paste YouTube links from clipboard', text: '📋 Paste', onclick: pasteFromClipboard }),
      activeTagInput
    ),
    // Search & Filter Bar
    h('div', { className: 'bar compact' }, fQuery, fType, fCat),
    // Selection & Dedup Bar
    h('div', { className: 'bar compact', style: 'justify-content:space-between' },
      h('div', { style: 'display:flex;gap:4px;flex-wrap:wrap' },
        h('button', { type: 'button', className: 'btn-xs', text: 'Select Shown', onclick: () => { getFiltered().forEach(v => v.selected = true); persistItems(); renderAll(); } }),
        h('button', { type: 'button', className: 'btn-xs', text: 'Unselect', onclick: () => { getFiltered().forEach(v => v.selected = false); persistItems(); renderAll(); } }),
        h('button', { type: 'button', className: 'btn-xs', text: 'Dedupe Titles', onclick: dedupeTitles }),
        h('button', { type: 'button', className: 'btn-xs btn-err', text: 'Del Selected', onclick: deleteSelected }),
        h('button', { type: 'button', className: 'btn-xs btn-err', text: 'Clear', onclick: clearAll })
      ),
      h('button', { type: 'button', className: 'btn-xs', text: '⬆ Import', onclick: () => importInput.click() }),
      importInput
    ),
    listEl,
    // Export Footer
    h('div', { className: 'ftr' },
      h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
        h('button', { type: 'button', className: 'btn-ok btn-xs', text: '⬇ Export JSON', onclick: exportJson }),
        h('button', { type: 'button', className: 'btn-acc2 btn-xs', text: '⬇ Export CSV', onclick: exportCsv }),
        h('button', { type: 'button', className: 'btn-xs', text: 'Copy URLs', onclick: copyUrls })
      ),
      shownCnt
    )
  );

  // Playlist Choice Modal (Trusted-Types-Safe)
  const plModalBg = h('div', { className: 'modal-bg hidden' });
  const plModalTitle = h('b', { text: 'Tambah Playlist ke Lilith' });
  const plModalSub = h('div', { className: 'modal-sub', text: '' });
  const plTagChk = h('input', { type: 'checkbox' });
  const plTagInput = h('input', { type: 'text', placeholder: 'Tag playlist (opsional)' });
  const plBtnAll = h('button', { type: 'button', className: 'btn-pri', text: 'Parse Semua di List' });
  const plBtnFirst = h('button', { type: 'button', className: 'btn-acc2', text: 'Video Pertama Saja' });
  const plBtnOpen = h('button', { type: 'button', className: 'btn-xs', text: 'Buka Halaman Playlist ↗' });
  const plBtnCancel = h('button', { type: 'button', className: 'btn-xs', text: 'Batal' });

  let PL_MODAL_STATE = null;

  function closePlaylistModal() {
    PL_MODAL_STATE = null;
    plModalBg.classList.add('hidden');
  }

  function applyOptionalTag(entry) {
    const tag = plTagChk.checked ? plTagInput.value.trim() : '';
    if (!tag) return entry;
    const tags = Array.isArray(entry.tags) ? [...entry.tags] : [];
    if (!tags.includes(tag)) tags.push(tag);
    return Object.assign({}, entry, { tags });
  }

  plBtnAll.addEventListener('click', () => {
    if (!PL_MODAL_STATE || !PL_MODAL_STATE.videos.length) return;
    const list = PL_MODAL_STATE.videos.map(applyOptionalTag);
    // Reverse before unshifting so #1 ends up at the top of the box
    addMany(list.slice().reverse());
    closePlaylistModal();
  });

  plBtnFirst.addEventListener('click', () => {
    if (!PL_MODAL_STATE) return;
    const first = PL_MODAL_STATE.videos[0] || (PL_MODAL_STATE.firstVideoId ? {
      id: PL_MODAL_STATE.firstVideoId,
      url: `https://www.youtube.com/watch?v=${PL_MODAL_STATE.firstVideoId}`,
      title: '',
      channel: PL_MODAL_STATE.channel || '',
      duration: null,
      isShort: false,
      tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [],
      selected: true,
      addedAt: Date.now(),
    } : null);
    if (!first) return showToast('Video pertama tidak ditemukan di playlist ini', 'warn');
    addItem(applyOptionalTag(first));
    closePlaylistModal();
  });

  plBtnOpen.addEventListener('click', () => {
    if (PL_MODAL_STATE?.url) window.open(PL_MODAL_STATE.url, '_blank');
    closePlaylistModal();
  });
  plBtnCancel.addEventListener('click', closePlaylistModal);
  plModalBg.addEventListener('click', e => { if (e.target === plModalBg) closePlaylistModal(); });

  plModalBg.appendChild(h('div', { className: 'modal' },
    h('div', { className: 'modal-hdr' },
      h('div', null, plModalTitle),
      h('button', { type: 'button', className: 'btn-xs', text: '✕', onclick: closePlaylistModal })
    ),
    plModalSub,
    h('div', { className: 'modal-tag-row' },
      h('label', { style: 'display:flex;align-items:center;gap:5px;cursor:pointer;white-space:nowrap' }, plTagChk, 'Tag:'),
      plTagInput
    ),
    h('div', { className: 'modal-actions' }, plBtnAll, plBtnFirst),
    h('div', { className: 'modal-footer' }, plBtnOpen, plBtnCancel)
  ));

  async function openPlaylistModal(info) {
    if (!info || !info.listId) return;
    const reqToken = Symbol('pl');
    PL_MODAL_STATE = {
      token: reqToken,
      listId: info.listId,
      url: info.url || `https://www.youtube.com/playlist?list=${info.listId}`,
      channel: info.channel || '',
      firstVideoId: info.firstVideoId || null,
      videos: [],
    };
    plModalTitle.textContent = info.title || `Playlist ${info.listId}`;
    plModalSub.textContent = 'Memuat daftar video di playlist…';
    plTagChk.checked = false;
    plTagInput.value = (info.title || '').slice(0, 60);
    plBtnAll.disabled = true;
    plBtnAll.textContent = 'Parse Semua di List (memuat…)';
    plBtnFirst.disabled = !info.firstVideoId;
    plBtnFirst.textContent = info.firstVideoId ? 'Video Pertama Saja' : 'Video Pertama Saja (memuat…)';
    plBtnOpen.style.display = location.pathname === '/playlist' && extractListId(location.href) === info.listId ? 'none' : '';
    plModalBg.classList.remove('hidden');

    try {
      const res = await fetchPlaylistVideos(info);
      if (!PL_MODAL_STATE || PL_MODAL_STATE.token !== reqToken) return;
      PL_MODAL_STATE.videos = res.videos || [];
      if (res.title) {
        plModalTitle.textContent = res.title;
        if (!plTagInput.value) plTagInput.value = res.title.slice(0, 60);
      }
      const n = PL_MODAL_STATE.videos.length;
      if (n > 0) {
        const firstTitle = PL_MODAL_STATE.videos[0].title || PL_MODAL_STATE.videos[0].id;
        plModalSub.textContent = `Ditemukan ${n} video di playlist. Pilih mau parse semua video di list atau video pertama saja (“${firstTitle}”).`;
        plBtnAll.disabled = false;
        plBtnAll.textContent = `Parse Semua di List (${n} video)`;
        plBtnFirst.disabled = false;
        plBtnFirst.textContent = 'Video Pertama Saja';
      } else {
        plModalSub.textContent = 'Belum ada daftar video yang terbaca dari halaman ini. Coba buka halaman playlist lalu klik tombol + Add Playlist.';
        plBtnAll.disabled = true;
        plBtnAll.textContent = 'Parse Semua di List (0)';
        plBtnFirst.disabled = !PL_MODAL_STATE.firstVideoId;
        plBtnFirst.textContent = 'Video Pertama Saja';
      }
    } catch (err) {
      if (!PL_MODAL_STATE || PL_MODAL_STATE.token !== reqToken) return;
      plModalSub.textContent = `Gagal memuat daftar playlist (${err.message}). Buka halaman playlist atau ambil video pertama saja.`;
      plBtnAll.disabled = true;
      plBtnAll.textContent = 'Parse Semua di List (gagal)';
      plBtnFirst.disabled = !PL_MODAL_STATE.firstVideoId;
      plBtnFirst.textContent = 'Video Pertama Saja';
    }
  }

  shadow.appendChild(styleEl);
  shadow.appendChild(toastsEl);
  shadow.appendChild(fab);
  shadow.appendChild(drawer);
  shadow.appendChild(plModalBg);

  function applyFabPos() {
    fab.style.right = SETTINGS.fabRight + 'px';
    fab.style.bottom = SETTINGS.fabBottom + 'px';
  }
  applyFabPos();

  function setDrawerOpen(open) {
    SETTINGS.open = !!open;
    drawer.classList.toggle('hidden', !SETTINGS.open);
    persistSettings();
    if (SETTINGS.open) renderAll();
  }
  if (SETTINGS.open) drawer.classList.remove('hidden');

  if (typeof GM_registerMenuCommand === 'function') {
    GM_registerMenuCommand('Toggle Lilith Link Harvester Box', () => setDrawerOpen(!SETTINGS.open));
    GM_registerMenuCommand('Grab Current Video to Lilith', () => {
      const cur = extractCurrentVideo();
      if (cur) addItem(cur);
      else showToast('Open a YouTube video or Short first', 'warn');
    });
  }

  // Draggable FAB
  let dragStart = null, dragged = false;
  fab.addEventListener('mousedown', e => {
    dragStart = { x: e.clientX, y: e.clientY, r: SETTINGS.fabRight, b: SETTINGS.fabBottom };
    dragged = false;
  });
  window.addEventListener('mousemove', e => {
    if (!dragStart) return;
    const dx = e.clientX - dragStart.x, dy = e.clientY - dragStart.y;
    if (Math.abs(dx) > 4 || Math.abs(dy) > 4) dragged = true;
    if (dragged) {
      SETTINGS.fabRight = Math.max(8, Math.min(window.innerWidth - 140, dragStart.r - dx));
      SETTINGS.fabBottom = Math.max(8, Math.min(window.innerHeight - 48, dragStart.b - dy));
      applyFabPos();
    }
  });
  window.addEventListener('mouseup', () => {
    if (dragStart && dragged) persistSettings();
    dragStart = null;
  });
  fab.addEventListener('click', () => {
    if (dragged) { dragged = false; return; }
    setDrawerOpen(!SETTINGS.open);
  });

  function showToast(msg, type = 'info', withUndo = false) {
    const t = h('div', { className: 'toast ' + type },
      h('span', { text: msg }),
      withUndo ? h('button', { type: 'button', text: 'Undo', onclick: () => { t.remove(); undoLast(); } }) : null
    );
    toastsEl.appendChild(t);
    setTimeout(() => t.remove(), withUndo ? 4500 : 2800);
  }

  /* ==================== Filtering & Rendering (Zero innerHTML) ==================== */
  function getFiltered() {
    const q = (fQuery.value || '').trim().toLowerCase();
    const ty = fType.value;
    const cat = fCat.value;
    return ITEMS.filter(v => {
      if (ty === 'short' && !v.isShort) return false;
      if (ty === 'video' && v.isShort) return false;
      if (cat === '__uncat__' && (v.tags || []).length > 0) return false;
      if (cat !== '__all__' && cat !== '__uncat__' && !(v.tags || []).includes(cat)) return false;
      if (q) {
        const hay = `${v.title} ${v.id} ${v.channel} ${(v.tags || []).join(' ')}`.toLowerCase();
        if (!q.split(/\s+/).every(tok => hay.includes(tok))) return false;
      }
      return true;
    });
  }

  function renderAll() {
    fabCnt.textContent = String(ITEMS.length);
    const selCnt = ITEMS.filter(v => v.selected !== false).length;
    hdrStats.textContent = `${ITEMS.length} saved · ${selCnt} selected`;

    // Rebuild tag dropdown safely
    const allTags = [...new Set(ITEMS.flatMap(v => v.tags || []))].sort();
    const prevCat = fCat.value || '__all__';
    fCat.replaceChildren(
      h('option', { value: '__all__', text: 'All Tags' }),
      h('option', { value: '__uncat__', text: 'Untagged' }),
      ...allTags.map(t => h('option', { value: t, text: t }))
    );
    if ([...fCat.options].some(o => o.value === prevCat)) fCat.value = prevCat;

    const list = getFiltered();
    shownCnt.textContent = `${list.length} / ${ITEMS.length} shown`;

    if (!list.length) {
      listEl.replaceChildren(
        h('div', { className: 'empty' },
          h('b', { text: 'Box is empty' }), h('br'),
          'Click ', h('b', { text: '+ Grab Video' }), ' below any video title, ', h('b', { text: '+ Playlist' }), ' on a playlist,', h('br'),
          'or ', h('b', { text: '+ Add Video' }), ' below cards in Home / Search.'
        )
      );
      return;
    }

    const frag = document.createDocumentFragment();
    for (const v of list) {
      const metaNodes = [h('span', { text: v.id })];
      if (v.duration != null) metaNodes.push(h('span', { text: '· ' + fmtDur(v.duration) }));
      if (v.channel) metaNodes.push(h('span', { text: '· ' + v.channel }));
      if (v.isShort) metaNodes.push(h('span', { className: 'chip short', text: 'Short' }));
      for (const t of (v.tags || [])) {
        metaNodes.push(h('span', {
          className: 'chip', title: 'Click to remove tag', text: `${t} ×`,
          onclick: () => {
            v.tags = (v.tags || []).filter(x => x !== t);
            persistItems(); renderAll();
          }
        }));
      }
      metaNodes.push(h('span', {
        className: 'chip add', text: '+ tag',
        onclick: () => {
          const tag = prompt('Add category tag (comma-separated for multiple):', SETTINGS.activeTag || '');
          if (tag && tag.trim()) {
            v.tags = v.tags || [];
            tag.split(',').map(s => s.trim()).filter(Boolean).forEach(t => {
              if (!v.tags.includes(t)) v.tags.push(t);
            });
            persistItems(); renderAll();
          }
        }
      }));

      const row = h('div', { className: 'item' },
        h('input', {
          type: 'checkbox', checked: v.selected !== false, style: 'margin-top:3px',
          onchange: e => { v.selected = e.target.checked; persistItems(); renderAll(); }
        }),
        h('div', { className: 'item-body' },
          h('div', { className: 'item-t', title: v.title || v.id },
            h('a', { href: v.url, target: '_blank', text: v.title || v.id })
          ),
          h('div', { className: 'item-meta' }, metaNodes)
        ),
        h('button', {
          type: 'button', className: 'btn-xs btn-err', title: 'Remove', text: '✕',
          onclick: () => {
            UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
            ITEMS = ITEMS.filter(x => x.id !== v.id);
            persistItems(); renderAll(); refreshPageBadges();
          }
        })
      );
      frag.appendChild(row);
    }
    listEl.replaceChildren(frag);
  }

  function syncSettingsUI() {
    optPageBtns.checked = SETTINGS.pageButtons;
    optRightClick.checked = SETTINGS.rightClickGrab;
    optCopy.checked = SETTINGS.copyCapture;
    optHover.checked = SETTINGS.hoverButton;
    optBadge.checked = SETTINGS.savedBadges;
    activeTagInput.value = SETTINGS.activeTag || '';
  }
  syncSettingsUI();

  /* ==================== Actions ==================== */
  function dedupeTitles() {
    UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
    const seen = new Set(), kept = [];
    let removed = 0;
    for (const v of ITEMS) {
      const k = (v.title || '').toLowerCase().replace(/[^a-z0-9 ]/g, ' ').replace(/\s+/g, ' ').trim();
      if (k && seen.has(k)) { removed++; continue; }
      if (k) seen.add(k);
      kept.push(v);
    }
    ITEMS = kept;
    persistItems(); renderAll(); refreshPageBadges();
    showToast(removed ? `Removed ${removed} duplicate-title item(s)` : 'No duplicate titles found', 'ok', removed > 0);
  }

  function deleteSelected() {
    const n = ITEMS.filter(v => v.selected !== false).length;
    if (!n || !confirm(`Remove ${n} selected video(s) from Lilith box?`)) return;
    UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
    ITEMS = ITEMS.filter(v => v.selected === false);
    persistItems(); renderAll(); refreshPageBadges();
    showToast(`Removed ${n} video(s)`, 'info', true);
  }

  function clearAll() {
    if (!ITEMS.length || !confirm(`Clear all ${ITEMS.length} videos from Lilith box?`)) return;
    UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
    ITEMS = [];
    persistItems(); renderAll(); refreshPageBadges();
    showToast('Cleared Lilith box', 'info', true);
  }

  function grabAllVisible() {
    const cards = [...document.querySelectorAll(CARD_SELECTOR)];
    const found = [];
    for (const c of cards) {
      if (c.offsetParent === null || isAdCard(c)) continue;
      const entry = extractFromCard(c);
      if (entry) found.push(entry);
    }
    if (!found.length) return showToast('No visible video cards found on this page', 'warn');
    addMany(found);
  }

  async function pasteFromClipboard() {
    try {
      const text = await navigator.clipboard.readText();
      importRawText(text);
    } catch (e) {
      const manual = prompt('Paste YouTube URLs or IDs (separated by spaces or newlines):');
      if (manual) importRawText(manual);
    }
  }

  function importRawText(text) {
    const trimmed = (text || '').trim();
    if (!trimmed) return showToast('Clipboard is empty', 'warn');
    if (trimmed.startsWith('[') || trimmed.startsWith('{')) {
      try {
        const d = JSON.parse(trimmed);
        const arr = Array.isArray(d) ? d : (d.videos || d.urls || d.items || []);
        const entries = arr.map(x => {
          if (typeof x === 'string') {
            const id = extractId(x);
            return id ? { id, url: `https://www.youtube.com/watch?v=${id}`, title: '', channel: '', duration: null, isShort: x.includes('/shorts/'), tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [], selected: true, addedAt: Date.now() } : null;
          }
          const id = extractId(x.id || x.url || x.link);
          return id ? {
            id, url: x.url || `https://www.youtube.com/watch?v=${id}`,
            title: String(x.title || '').trim(), channel: String(x.channel || '').trim(),
            duration: x.duration != null ? Number(x.duration) : null,
            isShort: Boolean(x.isShort || (x.url || '').includes('/shorts/')),
            tags: Array.isArray(x.tags) ? x.tags : (x.category ? String(x.category).split(/[|,;]/).map(s => s.trim()).filter(Boolean) : []),
            selected: true, addedAt: Date.now(),
          } : null;
        }).filter(Boolean);
        if (entries.length) return addMany(entries);
      } catch (e) {}
    }
    const entries = [];
    for (const ln of trimmed.split(/\r?\n/)) {
      for (const tok of ln.split(/[\s,;\t"]+/).filter(Boolean)) {
        const id = extractId(tok);
        if (id) {
          entries.push({
            id, url: tok.includes('/shorts/') ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
            title: '', channel: '', duration: null, isShort: tok.includes('/shorts/'),
            tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [], selected: true, addedAt: Date.now(),
          });
          break;
        }
      }
    }
    if (!entries.length) return showToast('No valid YouTube URLs found', 'warn');
    addMany(entries);
  }

  /* ==================== Export (JSON / CSV / URLs) ==================== */
  function getExportItems() {
    const sel = ITEMS.filter(v => v.selected !== false);
    return sel.length ? sel : ITEMS;
  }
  function downloadBlob(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 150);
  }
  function exportJson() {
    const list = getExportItems();
    if (!list.length) return showToast('Nothing to export', 'warn');
    const chipOrder = [...new Set(list.flatMap(v => v.tags || []))];
    const payload = {
      title: 'Lilith Harvested Archive',
      exportedAt: new Date().toISOString(),
      chipOrder,
      videos: list.map(v => ({
        id: v.id, url: v.url, title: v.title || '', duration: v.duration,
        channel: v.channel || '', tags: v.tags || [],
      })),
    };
    downloadBlob(`lilith_links_${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify(payload, null, 2), 'application/json');
    showToast(`Exported ${list.length} video(s) to JSON`, 'ok');
  }
  function exportCsv() {
    const list = getExportItems();
    if (!list.length) return showToast('Nothing to export', 'warn');
    const csvEsc = s => '"' + String(s ?? '').replace(/"/g, '""') + '"';
    const rows = ['url,id,title,duration,channel,categories'];
    for (const v of list) rows.push([v.url, v.id, v.title || '', v.duration ?? '', v.channel || '', (v.tags || []).join('|')].map(csvEsc).join(','));
    downloadBlob(`lilith_links_${new Date().toISOString().slice(0, 10)}.csv`, '\ufeff' + rows.join('\n'), 'text/csv;charset=utf-8');
    showToast(`Exported ${list.length} video(s) to CSV`, 'ok');
  }
  function copyUrls() {
    const list = getExportItems();
    if (!list.length) return showToast('Nothing to copy', 'warn');
    const txt = list.map(v => v.url).join('\n');
    if (typeof GM_setClipboard === 'function') GM_setClipboard(txt);
    else navigator.clipboard?.writeText(txt);
    showToast(`Copied ${list.length} URL(s) to clipboard`, 'ok');
  }

  /* ==================== Capture Triggers ==================== */
  document.addEventListener('contextmenu', e => {
    if (!SETTINGS.rightClickGrab) return;
    if (e.composedPath && e.composedPath().includes(host)) return;
    const entry = extractFromCard(e.target);
    if (entry) addItem(entry);
  }, true);

  document.addEventListener('copy', () => {
    if (!SETTINGS.copyCapture) return;
    setTimeout(() => {
      try {
        const sel = window.getSelection()?.toString() || '';
        const id = extractId(sel);
        if (id) {
          addItem({
            id, url: sel.includes('/shorts/') ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
            title: '', channel: '', duration: null, isShort: sel.includes('/shorts/'),
            tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [], selected: true, addedAt: Date.now(),
          });
        }
      } catch (e) {}
    }, 30);
  }, true);

  if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    try {
      const origWrite = navigator.clipboard.writeText.bind(navigator.clipboard);
      Object.defineProperty(navigator.clipboard, 'writeText', {
        configurable: true,
        writable: true,
        value: function (text) {
          try {
            if (SETTINGS.copyCapture) {
              const id = extractId(text);
              if (id) {
                const cur = extractCurrentVideo();
                if (cur && cur.id === id) addItem(cur);
                else addItem({
                  id, url: String(text).includes('/shorts/') ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
                  title: '', channel: '', duration: null, isShort: String(text).includes('/shorts/'),
                  tags: SETTINGS.activeTag ? [SETTINGS.activeTag] : [], selected: true, addedAt: Date.now(),
                });
              }
            }
          } catch (err) {}
          return origWrite(text);
        }
      });
    } catch (e) {
      // Some hardened tabs/browsers make Clipboard.writeText read-only; keep running without throwing.
    }
  }

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !plModalBg.classList.contains('hidden')) {
      closePlaylistModal();
      return;
    }
    if (!e.altKey || e.ctrlKey || e.metaKey) return;
    const k = e.key.toLowerCase();
    if (k === 'l') { e.preventDefault(); setDrawerOpen(!SETTINGS.open); }
    else if (k === 'g') {
      e.preventDefault();
      const cur = extractCurrentVideo();
      if (cur) addItem(cur);
      else showToast('No active YouTube video to grab', 'warn');
    }
  });

  /* ==================== On-Page Buttons: Video, Shorts, Playlist & Thumbnails ==================== */
  const pageStyle = document.createElement('style');
  pageStyle.textContent = `
    .lilith-card-bar {
      display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
      margin: 6px 0 2px; padding: 0; width: 100%; z-index: 20;
      position: relative; pointer-events: auto;
    }
    .lilith-card-btn {
      display: inline-flex; align-items: center; gap: 4px;
      padding: 4px 10px; border-radius: 999px;
      border: 1px solid rgba(255,255,255,0.22);
      background: linear-gradient(135deg, #e14d7b, #c73869); color: #fff;
      font: 700 11.5px/1.2 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      cursor: pointer; opacity: 1; white-space: nowrap;
      transition: filter 0.14s, transform 0.12s, background 0.14s;
      pointer-events: auto; box-shadow: 0 1px 6px rgba(0,0,0,0.28);
    }
    .lilith-card-btn:hover { filter: brightness(1.1); transform: translateY(-1px); }
    .lilith-card-btn.playlist {
      background: linear-gradient(135deg, #7c6cf6, #5f4ee3); color: #fff;
    }
    .lilith-card-btn.saved {
      background: #2ea862; color: #041d0d; border-color: rgba(255,255,255,0.3);
    }

    .lilith-title-bar {
      display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
      width: 100%; flex-basis: 100%; margin: 8px 0 6px; padding: 0;
      clear: both; z-index: 20;
    }
    .lilith-inline-group {
      display: inline-flex; align-items: center; gap: 6px; margin-left: 8px;
      vertical-align: middle; flex-shrink: 0; z-index: 20;
    }
    .lilith-inline-btn {
      display: inline-flex; align-items: center; justify-content: center; gap: 5px;
      height: 36px; padding: 0 14px; border-radius: 999px;
      border: 1px solid rgba(255,255,255,0.22);
      background: linear-gradient(135deg, #e14d7b, #c73869); color: #fff;
      font: 700 13px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      cursor: pointer; white-space: nowrap; transition: filter 0.14s, transform 0.12s, background 0.14s;
      box-shadow: 0 2px 10px rgba(0,0,0,0.28);
    }
    .lilith-inline-btn:hover { filter: brightness(1.1); transform: translateY(-1px); }
    .lilith-inline-btn.playlist {
      background: linear-gradient(135deg, #7c6cf6, #5f4ee3);
    }
    .lilith-inline-btn.saved {
      background: #2ea862; color: #041d0d; border-color: rgba(255,255,255,0.3);
    }

    .lilith-short-action {
      display: flex; flex-direction: column; align-items: center; gap: 4px;
      margin: 10px 0; z-index: 30;
    }
    .lilith-short-btn {
      width: 48px; height: 48px; border-radius: 50%;
      border: 1px solid rgba(255,255,255,0.25);
      background: linear-gradient(135deg, #e14d7b, #c73869); color: #fff;
      font: 800 18px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      cursor: pointer; display: flex; align-items: center; justify-content: center;
      box-shadow: 0 4px 14px rgba(0,0,0,0.45);
    }
    .lilith-short-btn.saved { background: #2ea862; color: #041d0d; }
    .lilith-short-lbl {
      font: 700 11px/1.1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      color: #fff; text-shadow: 0 1px 3px rgba(0,0,0,0.85);
    }

    .lilith-float-bar {
      position: fixed; right: 18px; bottom: 72px; z-index: 2147483635;
      display: flex; gap: 6px; align-items: center;
    }
  `;
  (document.head || document.documentElement).appendChild(pageStyle);

  function toggleVideoEntry(entry) {
    if (!entry || !entry.id) return;
    if (hasId(entry.id)) {
      UNDO_SNAPSHOT = JSON.parse(JSON.stringify(ITEMS));
      ITEMS = ITEMS.filter(x => x.id !== entry.id);
      persistItems(); renderAll(); refreshPageBadges();
      showToast(`Removed from Lilith box: ${entry.title || entry.id}`, 'info', true);
    } else {
      addItem(entry);
    }
  }

  function makeInlineBtn(label, extraClass, title, onClick) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'lilith-inline-btn' + (extraClass ? ' ' + extraClass : '');
    b.textContent = label;
    if (title) b.title = title;
    b.addEventListener('click', ev => {
      ev.preventDefault();
      ev.stopPropagation();
      onClick(ev);
    });
    return b;
  }

  function removePageInjectedButtons() {
    document.querySelectorAll('.lilith-title-bar, .lilith-inline-group, .lilith-short-action, .lilith-float-bar').forEach(el => el.remove());
  }

  function findWatchTitleAnchor() {
    return document.querySelector(
      'ytd-watch-metadata #title, #above-the-fold #title, ytd-watch-metadata h1, h1.ytd-watch-metadata, #info-contents h1.title'
    );
  }

  function findPlaylistTitleAnchor() {
    return document.querySelector(
      'yt-page-header-view-model .yt-page-header-view-model__page-header-headline, ' +
      'yt-page-header-view-model h1, ' +
      'ytd-playlist-header-renderer #text, ' +
      'ytd-playlist-header-renderer .metadata-wrapper, ' +
      'ytd-playlist-header-renderer h1'
    );
  }

  function ensureTitleBar(ctx, anchor) {
    document.querySelectorAll(`.lilith-inline-group[data-lilith-ctx="${ctx}"]`).forEach(el => el.remove());
    let bar = document.querySelector(`.lilith-title-bar[data-lilith-ctx="${ctx}"]`);
    if (!anchor || !anchor.parentElement) {
      if (bar) bar.remove();
      let fb = document.querySelector(`.lilith-float-bar[data-lilith-ctx="${ctx}"]`);
      if (!fb) {
        fb = document.createElement('div');
        fb.className = 'lilith-float-bar';
        fb.dataset.lilithCtx = ctx;
        (document.body || document.documentElement).appendChild(fb);
      }
      return fb;
    }
    document.querySelectorAll('.lilith-float-bar').forEach(el => el.remove());
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'lilith-title-bar';
      bar.dataset.lilithCtx = ctx;
    }
    if (bar.previousElementSibling !== anchor) {
      anchor.insertAdjacentElement('afterend', bar);
    }
    return bar;
  }

  function ensureWatchButtons() {
    const vid = extractId(location.href);
    if (!vid) return;
    const saved = hasId(vid);
    const listId = extractListId(location.href);

    document.querySelectorAll('.lilith-short-action, .lilith-title-bar[data-lilith-ctx="playlist"]').forEach(el => el.remove());
    const group = ensureTitleBar('watch', findWatchTitleAnchor());

    const stateKey = `watch|${vid}|${saved}|${listId || ''}`;
    if (group.dataset.lilithState === stateKey && group.childElementCount > 0) return;
    group.dataset.lilithState = stateKey;

    const vidBtn = makeInlineBtn(
      saved ? '✓ Added to Lilith' : '+ Grab Video to Lilith',
      saved ? 'saved' : '',
      saved ? 'Sudah di Lilith box (klik untuk hapus)' : 'Tambah video ini ke Lilith box',
      () => toggleVideoEntry(extractCurrentVideo())
    );
    const nodes = [vidBtn];
    if (listId) {
      nodes.push(makeInlineBtn(
        '+ Grab Playlist',
        'playlist',
        'Parse semua video di playlist atau video pertama saja',
        () => openPlaylistModal({
          listId,
          url: `https://www.youtube.com/playlist?list=${listId}`,
          title: extractPlaylistPageTitle(listId),
          firstVideoId: extractPlaylistFromDom(listId)[0]?.id || vid,
        })
      ));
    }
    group.replaceChildren(...nodes);
  }

  function ensureShortsButton() {
    const vid = extractId(location.href);
    if (!vid) return;
    const saved = hasId(vid);
    document.querySelectorAll('.lilith-inline-group').forEach(el => el.remove());

    const activeRenderer = document.querySelector('ytd-reel-video-renderer[is-active]') ||
      document.querySelector('ytd-reel-video-renderer');
    const rail = activeRenderer?.querySelector('#actions, reel-action-bar-view-model');

    // Remove stale buttons on inactive Shorts
    document.querySelectorAll('.lilith-short-action').forEach(el => {
      if (!rail || el.parentElement !== rail) el.remove();
    });

    if (rail) {
      document.querySelectorAll('.lilith-float-bar').forEach(el => el.remove());
      let wrap = rail.querySelector('.lilith-short-action');
      if (!wrap) {
        wrap = document.createElement('div');
        wrap.className = 'lilith-short-action';
        rail.insertBefore(wrap, rail.firstChild);
      }
      const stateKey = `short|${vid}|${saved}`;
      if (wrap.dataset.lilithState === stateKey) return;
      wrap.dataset.lilithState = stateKey;

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lilith-short-btn' + (saved ? ' saved' : '');
      btn.textContent = saved ? '✓' : '+';
      btn.title = saved ? 'Sudah di Lilith box (klik untuk hapus)' : 'Tambah Short ini ke Lilith box';
      btn.addEventListener('click', ev => {
        ev.preventDefault();
        ev.stopPropagation();
        toggleVideoEntry(extractCurrentVideo());
      });
      const lbl = document.createElement('span');
      lbl.className = 'lilith-short-lbl';
      lbl.textContent = saved ? 'Added' : 'Add';
      wrap.replaceChildren(btn, lbl);
    } else {
      let fb = document.querySelector('.lilith-float-bar[data-lilith-ctx="shorts"]');
      if (!fb) {
        fb = document.createElement('div');
        fb.className = 'lilith-float-bar';
        fb.dataset.lilithCtx = 'shorts';
        document.body.appendChild(fb);
      }
      const stateKey = `shortfb|${vid}|${saved}`;
      if (fb.dataset.lilithState === stateKey) return;
      fb.dataset.lilithState = stateKey;

      fb.replaceChildren(makeInlineBtn(
        saved ? '✓ Added Short' : '+ Add Short',
        saved ? 'saved' : '',
        saved ? 'Sudah di Lilith box (klik untuk hapus)' : 'Tambah Short ini ke Lilith box',
        () => toggleVideoEntry(extractCurrentVideo())
      ));
    }
  }

  function ensurePlaylistPageButton() {
    const listId = extractListId(location.href);
    if (!listId) return;
    document.querySelectorAll('.lilith-short-action, .lilith-title-bar[data-lilith-ctx="watch"]').forEach(el => el.remove());

    const group = ensureTitleBar('playlist', findPlaylistTitleAnchor());

    const domCount = extractPlaylistFromDom(listId).length;
    const stateKey = `pl|${listId}|${domCount}`;
    if (group.dataset.lilithState === stateKey && group.childElementCount > 0) return;
    group.dataset.lilithState = stateKey;

    group.replaceChildren(makeInlineBtn(
      domCount ? `+ Grab Playlist (${domCount})` : '+ Grab Playlist',
      'playlist',
      'Pilih: parse semua video di list atau video pertama saja',
      () => openPlaylistModal({
        listId,
        url: `https://www.youtube.com/playlist?list=${listId}`,
        title: extractPlaylistPageTitle(listId),
        firstVideoId: extractPlaylistFromDom(listId)[0]?.id || null,
      })
    ));
  }

  function refreshCurrentPageButtons() {
    if (!SETTINGS.pageButtons) {
      removePageInjectedButtons();
      return;
    }
    try {
      const p = location.pathname;
      if (p === '/watch' && extractId(location.href)) {
        ensureWatchButtons();
      } else if (p.startsWith('/shorts/') && extractId(location.href)) {
        document.querySelectorAll('.lilith-title-bar').forEach(el => el.remove());
        ensureShortsButton();
      } else if (p === '/playlist' && extractListId(location.href)) {
        ensurePlaylistPageButton();
      } else {
        removePageInjectedButtons();
      }
    } catch (e) {}
  }

  function findCardMetaAnchor(card) {
    const selectors = [
      'yt-lockup-metadata-view-model .ytLockupMetadataViewModelTextContainer',
      'yt-lockup-metadata-view-model',
      '.shortsLockupViewModelHostOutsideMetadata',
      '#meta',
      '#details',
    ];
    for (const sel of selectors) {
      const el = card.querySelector(sel);
      if (el) return { el, mode: 'append' };
    }
    const h3 = card.querySelector('h3');
    if (h3 && h3.parentElement) return { el: h3, mode: 'after' };
    return null;
  }

  function ensureCardBar(card, anchorInfo) {
    if (!anchorInfo || !anchorInfo.el) return null;
    // Remove any legacy thumbnail overlay buttons
    card.querySelectorAll('.lilith-thumb-btn').forEach(el => el.remove());

    let bar = card.querySelector('.lilith-card-bar');
    if (anchorInfo.mode === 'append') {
      if (bar && bar.parentElement !== anchorInfo.el) { bar.remove(); bar = null; }
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'lilith-card-bar';
        anchorInfo.el.appendChild(bar);
      }
    } else {
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'lilith-card-bar';
      }
      if (bar.previousElementSibling !== anchorInfo.el) {
        anchorInfo.el.insertAdjacentElement('afterend', bar);
      }
    }
    return bar;
  }

  function decorateCard(card) {
    if (isAdCard(card)) return;
    // Skip outer container if it wraps a 2026 inner view-model card (avoids duplicate buttons)
    if (card.matches && card.matches('ytd-rich-item-renderer') &&
        card.querySelector('yt-lockup-view-model, ytm-shorts-lockup-view-model-v2, ytm-shorts-lockup-view-model')) {
      card.querySelectorAll(':scope > .lilith-card-bar, .lilith-thumb-btn').forEach(el => el.remove());
      return;
    }

    const anchorInfo = findCardMetaAnchor(card);
    if (!anchorInfo) return;

    // Playlist card? Inject "+ Playlist" button below title that asks all vs first video
    const plInfo = extractPlaylistCardInfo(card);
    if (plInfo && !(card.matches && card.matches('ytd-playlist-video-renderer, ytd-playlist-panel-video-renderer'))) {
      if (!SETTINGS.hoverButton) {
        card.querySelectorAll('.lilith-card-bar, .lilith-thumb-btn').forEach(el => el.remove());
        return;
      }
      const bar = ensureCardBar(card, anchorInfo);
      if (!bar) return;
      const stateKey = `plcard|${plInfo.listId}`;
      if (bar.dataset.lilithState === stateKey && bar.childElementCount > 0) return;
      bar.dataset.lilithState = stateKey;

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'lilith-card-btn playlist';
      btn.dataset.lilithKind = 'playlist';
      btn.textContent = '+ Add Playlist';
      btn.title = 'Tambah playlist (pilihan: semua video atau video pertama)';
      btn.addEventListener('click', ev => {
        ev.preventDefault();
        ev.stopPropagation();
        const freshPl = extractPlaylistCardInfo(card);
        if (freshPl) openPlaylistModal(freshPl);
      });
      bar.replaceChildren(btn);
      return;
    }

    const entry = extractFromCard(card);
    if (!entry) return;

    const saved = hasId(entry.id);
    if (!SETTINGS.hoverButton && !(SETTINGS.savedBadges && saved)) {
      card.querySelectorAll('.lilith-card-bar, .lilith-thumb-btn').forEach(el => el.remove());
      return;
    }

    const bar = ensureCardBar(card, anchorInfo);
    if (!bar) return;
    const stateKey = `vcard|${entry.id}|${saved}|${SETTINGS.savedBadges}`;
    if (bar.dataset.lilithState === stateKey && bar.childElementCount > 0) return;
    bar.dataset.lilithState = stateKey;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lilith-card-btn' + (saved && SETTINGS.savedBadges ? ' saved' : '');
    btn.dataset.lilithKind = 'video';
    btn.textContent = saved ? '✓ Added' : '+ Add Video';
    btn.title = saved ? 'Sudah di Lilith box (klik untuk hapus)' : 'Tambah video ini ke Lilith box';
    btn.addEventListener('click', ev => {
      ev.preventDefault();
      ev.stopPropagation();
      toggleVideoEntry(extractFromCard(card));
    });
    bar.replaceChildren(btn);
  }

  let badgeTimer = null;
  function refreshPageBadges() {
    clearTimeout(badgeTimer);
    badgeTimer = setTimeout(() => {
      try {
        refreshCurrentPageButtons();
        document.querySelectorAll(ALL_CARD_SELECTOR).forEach(decorateCard);
      } catch (e) {}
    }, 180);
  }

  const mo = new MutationObserver(muts => {
    const relevant = muts.some(m => {
      const t = m.target;
      if (t && t.closest && t.closest('.lilith-title-bar, .lilith-card-bar, .lilith-inline-group, .lilith-short-action, .lilith-float-bar')) return false;
      for (const n of m.addedNodes) {
        if (n.nodeType === 1 && n.classList && (n.classList.contains('lilith-thumb-btn') || n.classList.contains('lilith-card-bar') || n.classList.contains('lilith-title-bar') || n.classList.contains('lilith-inline-group') || n.classList.contains('lilith-short-action') || n.classList.contains('lilith-float-bar'))) continue;
        return true;
      }
      return false;
    });
    if (relevant) refreshPageBadges();
  });

  function startObserver() {
    const target = document.body || document.documentElement;
    if (target) {
      try { mo.observe(target, { childList: true, subtree: true }); } catch (e) {}
    } else {
      document.addEventListener('DOMContentLoaded', () => {
        try { mo.observe(document.body || document.documentElement, { childList: true, subtree: true }); } catch (e) {}
        refreshPageBadges();
      }, { once: true });
    }
  }
  startObserver();

  // Catch SPA navigations, restored tabs, background tabs, and prerender activation reliably
  let lastHref = location.href;
  setInterval(() => {
    const needsBtn = SETTINGS.pageButtons && (
      (location.pathname === '/watch' && extractId(location.href) && !document.querySelector('.lilith-title-bar[data-lilith-ctx="watch"]')) ||
      (location.pathname === '/playlist' && extractListId(location.href) && !document.querySelector('.lilith-title-bar[data-lilith-ctx="playlist"]')) ||
      (location.pathname.startsWith('/shorts/') && extractId(location.href) && !document.querySelector('.lilith-short-action, .lilith-float-bar[data-lilith-ctx="shorts"]'))
    );
    if (location.href !== lastHref || needsBtn) {
      lastHref = location.href;
      refreshPageBadges();
    }
  }, 1000);

  window.addEventListener('yt-navigate-finish', refreshPageBadges);
  window.addEventListener('yt-page-data-updated', refreshPageBadges);
  window.addEventListener('popstate', refreshPageBadges);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshPageBadges(); });
  document.addEventListener('prerenderingchange', refreshPageBadges);
  window.addEventListener('focus', refreshPageBadges);

  renderAll();
  refreshPageBadges();
})();
