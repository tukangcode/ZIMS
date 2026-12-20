// Run before any archive titles, filenames or other user data are rendered.
const ZimsUI = (() => {
  const messages = /*MESSAGES*/{};
  const menu = document.getElementById('btnLang');
  const names = {en:'English', id:'Indonesia', es:'Español', zh:'简体中文', ru:'Русский'};
  let lang = document.body.dataset.language || 'en';
  try {
    const stored = localStorage.getItem('zmk_lang');
    if (Object.hasOwnProperty.call(names,stored)) lang = stored;
  } catch {}
  for (const [code,label] of Object.entries(names)) menu.add(new Option(label,code));
  const translate = key => messages[lang]?.[key] || messages.en[key] || key;
  const entries = [];
  function register(node,property) {
    const original = node[property];
    const key = original.trim().replace(/\s+/g,' ').replace(/^[^\w]+(?=[a-zA-Z])/u,'').trim();
    if (!key || !Object.values(messages).some(d=>Object.prototype.hasOwnProperty.call(d,key))) return;
    const prefix = original.match(/^\s*(?:[^\w\s]+\s+(?=[a-zA-Z]))?/u)[0];
    const suffix = original.match(/\s*$/)[0];
    let previous = original;
    entries.push(() => {
      if (!node.isConnected || node[property] !== previous) return;
      const translated = translate(key);
      previous = translated===key ? original : prefix+translated+suffix;
      node[property]=previous;
    });
  }
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node=walker.currentNode;
    if (node.parentElement.closest('script,style,textarea,pre,code,#btnLang,[data-live]')) continue;
    if(node.parentElement.matches('option:not([value])')) node.parentElement.value=node.parentElement.text;
    register(node,'nodeValue');
  }
  for(const node of document.body.querySelectorAll('[title],[placeholder]')) {
    if(node.title)register(node,'title');
    if(node.placeholder)register(node,'placeholder');
  }
  function apply() {
    document.documentElement.lang=lang==='zh'?'zh-Hans':lang;
    menu.value=lang;
    entries.forEach(update=>update());
    document.dispatchEvent(new Event('zims-language'));
  }
  menu.onchange=()=>{
    lang=menu.value;
    try {localStorage.setItem('zmk_lang',lang);} catch {}
    apply();
  };
  apply();
  return {t:translate};
})();
