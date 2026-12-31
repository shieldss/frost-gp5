// TONE3000 personal library + the provider's official Select flow.
// Credentials stay in memory with the dialog; only the publishable ID is saved.
import * as T from './tone3000.js?v=1.21.22';

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
const button = (text, click, primary = false) => el('button', {type:'button', className:'btn ' + (primary ? 'primary' : 'ghost') + ' small', textContent:text, onclick:click});
const safeImage = raw => { try { const u = new URL(raw); return u.protocol === 'https:' && !u.username && !u.password ? u.href : ''; } catch { return ''; } };
function image(raw, cls) {
  const src = safeImage(raw);
  return src ? el('img', {src, alt:'', className:cls, loading:'lazy', referrerPolicy:'no-referrer'}) : el('span', {className:cls+' t3k-placeholder', textContent:'♪'});
}
function toneCard(tone, action) {
  return el('button', {type:'button', className:'t3k-card', onclick:action},
    image(tone.images?.[0],'t3k-cover'),
    el('span',{className:'t3k-card-info'}, el('strong',{textContent:tone.title || 'Untitled tone'}),
      el('small',{textContent:(tone.gear || 'Gear')+' · '+String(tone.format || '').toUpperCase()}),
      el('span',{className:'t3k-creator'},image(tone.user?.avatar_url,'t3k-avatar'),el('small',{textContent:T.credit(tone)}))));
}

/** Popup opened synchronously from the user's click (PKCE hashing is asynchronous).
 *  Only the popup itself and exact returned state can authorize a session. */
export async function selectTone({clientId, kind, signal, open = (...args) => window.open(...args), host = window}) {
  const pop = open('about:blank','_blank','popup,width=640,height=800');
  if (!pop) throw new Error('Allow pop-ups for Frost Studio, then choose Browse TONE3000 again.');
  const redirectUri = new URL('tone3000_callback.html',host.location.href).href.replace(/[?#].*$/,'');
  let cleanup = () => {};
  try {
    const {verifier,challenge} = await T.pkcePair(), state = T.base64url(crypto.getRandomValues(new Uint8Array(24)));
    if (signal?.aborted || pop.closed) return null;
    const result = new Promise(resolve => {
      let closing = 0;
      const on = e => {
        if (e.origin === host.location.origin && e.source === pop && typeof e.data?.tone3000 === 'string') finish(e.data.tone3000);
      };
      const abort = () => finish(null);
      const timer = setInterval(() => { if (pop.closed && ++closing >= 3) finish(null); }, 200);
      const expiry = setTimeout(() => finish(null), 10 * 60 * 1000);
      function finish(value) { cleanup(); resolve(value); }
      cleanup = () => { clearInterval(timer); clearTimeout(expiry); host.removeEventListener('message',on); signal?.removeEventListener('abort',abort); };
      host.addEventListener('message',on);
      signal?.addEventListener('abort',abort,{once:true});
    });
    pop.location.href = T.authorizeUrl({clientId, redirectUri, challenge, state, kind});
    const search = await result;
    if (!search || signal?.aborted) return null;
    const cb = T.parseCallback(search);
    if (cb.state !== state) throw new Error('The TONE3000 response did not match this request.');
    if (cb.error) throw new Error('TONE3000 sign-in was not completed.');
    if (!cb.code) return null;
    const token = await T.exchangeCode({code:cb.code,verifier,redirectUri,clientId,base:T.apiBase()});
    return {token, toneId:cb.canceled ? null : cb.toneId};
  } finally { cleanup(); try { pop.close(); } catch {} }
}

/** Modal is created only on demand. Imports enter the normal file pipeline,
 *  so validation, slot selection and overwrite protection are unchanged. */
let active = null;
export function openToneBrowser({kind, importFile, isBlocked = () => false}) {
  if (active?.open) { active.focus(); return; }
  const abort = new AbortController();
  let token = '', section = 'favorited', page = 1, more = false, selected = null, variants = [], modelPage = 1, modelMore = false, busy = false;
  const d = active = el('dialog',{className:'t3k-dialog'}); d.setAttribute('aria-labelledby','t3k-title');
  const title = el('h2',{id:'t3k-title',textContent:'TONE3000 · '+(kind === 'cabs' ? 'Cabinet IRs' : 'NAM captures')});
  const status = el('p',{className:'hint',textContent:''}); status.setAttribute('role','status');
  const account = el('div',{className:'t3k-account'});
  const keyInput = el('input',{type:'text',value:T.clientId(),autocomplete:'off',spellcheck:false,placeholder:'Publishable client ID'});
  const keyLink = el('a',{href:T.SITE+'/settings',target:'_blank',rel:'noopener noreferrer',textContent:'TONE3000 settings'});
  const keySetup = el('details',{className:'t3k-setup',open:!T.clientId(),hidden:!!T.CLIENT_ID},el('summary',{textContent:'Connection settings'}),
    el('p',{className:'hint'},'Generate a publishable key in ',keyLink,'. This is not the secret key. Enter it once on each device.'),
    el('label',{className:'t3k-key'},el('span',{className:'inputlabel',textContent:'Publishable client ID'}),keyInput));
  const setupSave = button('Save connection',()=>{try{T.saveClientId(keyInput.value); token=''; selected=null; variants=[]; details.hidden=true; rows.replaceChildren(); account.replaceChildren(); keySetup.open=false; setStatus('Connection saved. Choose Browse TONE3000 to sign in and find a tone.'); render();}catch(e){setStatus(e.message,true);}},true);
  const forget = button('Forget key',()=>{try{T.clearClientId(); keyInput.value=''; token=''; selected=null; account.replaceChildren(); rows.replaceChildren(); details.hidden=true; setStatus('TONE3000 connection cleared.');render();}catch(e){setStatus('Could not clear connection.',true);}});
  keySetup.append(el('div',{className:'actions'},setupSave,forget),el('p',{className:'hint',textContent:'OAuth callback: '+new URL('tone3000_callback.html',location.href).href.replace(/[?#].*$/,'')}));
  const browse = button('Browse TONE3000',startBrowse,true);
  const query = el('input',{type:'search',placeholder:'Search your saved tones',autocomplete:'off'});query.setAttribute('aria-label','Search your saved TONE3000 tones');
  const search = button('Search',()=>loadList(true));
  const tabs = el('div',{className:'t3k-tabs'});
  const rows = el('div',{className:'t3k-grid'});
  const next = button('Load more',()=>loadList(false)); next.hidden=true;
  const library = el('section',{hidden:true},el('div',{className:'t3k-list-heading'},el('h3',{textContent:'Your TONE3000 library'}),tabs),el('form',{className:'t3k-search',onsubmit:e=>{e.preventDefault();loadList(true);}},query,search),rows,next);
  const details = el('section',{className:'t3k-details',hidden:true});
  const close = button('Close',()=>d.close());
  const heading = el('div',{className:'t3k-head'},el('div',{},el('div',{className:'eyebrow',textContent:'Direct import'}),title),close);
  const intro = el('p',{className:'hint',textContent:'Browse real gear captures and speaker impulses on TONE3000, then choose a file to import directly. No download folder or manual file transfer.'});
  d.append(heading,intro,keySetup,el('div',{className:'t3k-toolbar'},browse,account),status,details,library);
  document.body.append(d);
  d.addEventListener('close',()=>{abort.abort(); token=''; selected=null; variants=[]; active=null; d.remove();},{once:true});
  const alive = () => !abort.signal.aborted && d.open;
  const setStatus = (msg,error=false) => { if(alive()){status.textContent=msg;status.classList.toggle('why',error);} };
  function render() {
    browse.disabled=busy || !T.clientId(); setupSave.disabled=busy; forget.disabled=busy; keyInput.disabled=busy;
    library.hidden=!token; next.hidden=!more; next.disabled=busy; search.disabled=busy;
    query.disabled=search.disabled=busy || ['trending','latest'].includes(section);
    for (const b of tabs.querySelectorAll('button')) b.disabled=busy;
    for (const b of rows.querySelectorAll('button')) b.disabled=busy;
    for (const b of details.querySelectorAll('button')) b.disabled=busy || (b.dataset.requiresVariant==='true' && !variants.length);
  }
  async function task(fn) {
    if(busy || !alive()) return;
    busy=true; render();
    try { await fn(); }
    catch(e) { if (e.status === 401) {token='';account.replaceChildren();selected=null;details.hidden=true;} if(alive()) setStatus(e.message || 'TONE3000 could not be reached.',true); }
    finally { busy=false; if(alive()) render(); }
  }
  const api = () => ({token,base:T.apiBase(),signal:abort.signal});
  function renderTabs() {
    tabs.replaceChildren(...[['favorited','Favorites'],['created','Created'],['downloaded','Downloaded'],['trending','Trending'],['latest','Latest']].map(([id,label])=>{
      const b=button(label,()=>{if(busy || !alive()) return; section=id; query.value=''; loadList(true);});
      b.disabled=busy; b.setAttribute('aria-pressed',String(section===id));return b;
    }));
  }
  async function fetchList(reset) {
    const requested=reset?1:page+1;
    if(reset){rows.replaceChildren();more=false;}
    renderTabs(); setStatus('Loading tones…');
    const out=await T.libraryTones({section,kind,page:requested,query:query.value,...api()});
    if(!alive()) return; page=requested; more=out.more;
    for(const t of out.tones) rows.append(toneCard(t,()=>task(()=>loadTone(t.id))));
    setStatus(rows.children.length ? '' : 'No compatible tones on this page. Browse TONE3000 for more.');
    render();
  }
  const loadList = reset => task(()=>fetchList(reset));
  async function startBrowse() {
    // Start the popup before any await so mobile browsers honor the user gesture.
    await task(async()=>{
      setStatus('Choose a tone in the TONE3000 window.');
      const result=await selectTone({clientId:T.clientId(),kind,signal:abort.signal});
      if(!alive())return;
      if(!result){setStatus('No tone selected.');return;}
      token=result.token; library.hidden=false; renderTabs();
      try {const u=await T.userProfile(api());if(alive())account.replaceChildren(image(u.avatar_url,'t3k-avatar'),el('span',{textContent:'@'+u.username}));}catch(e){if(e.status===401)throw e;}
      if(!alive())return;
      if(result.toneId) {
        await loadTone(result.toneId);
        // Keep the user's bounded list available in the same dialog. A list error must not discard the selected tone.
        try { await fetchList(true); } catch(e) { if(e.status===401)throw e; }
        if(alive()) details.scrollIntoView({block:'nearest'});
      } else await fetchList(true);
    });
  }
  async function loadTone(id, append=false) {
    setStatus('Loading available files…');
    if(!append){selected=null;variants=[];modelPage=1;details.hidden=true;}else modelPage++;
    const out=await T.toneFiles({toneId:id,kind,page:modelPage,...api()});
    if(!alive())return;
    selected=out.tone;modelMore=out.more;variants.push(...T.usable(out.models,kind));
    showDetails();
    setStatus(variants.length?'':'No compatible files on this page. Choose another tone or load more variants.');
  }
  function showDetails(){
    details.hidden=false;
    const picker=el('select'); picker.setAttribute('aria-label','Model or IR variant');
    variants.forEach((m,i)=>picker.append(el('option',{value:String(i),textContent:m.name+(kind==='amps'&&m.size?' · '+m.size:'')})));
    const load=button('Import into Frost',()=>task(async()=>{
      const model=variants[Number(picker.value)];if(!model||!selected)return;
      if(isBlocked())throw new Error('Finish the current pedal operation or conversion before importing.');
      const tone=selected;setStatus('Importing '+model.name+'…');
      const data=await T.download({model,token,signal:abort.signal,relay:T.relayRoot()});
      if(!alive())return;
      if(isBlocked())throw new Error('Another operation started. Finish it, then import again.');
      const file=new File([data],T.fileName(model,tone,kind));
      const ok=await importFile(file,tone);
      if(alive() && ok!==false){d.close();}
      else if(alive())setStatus('The file could not be imported. Check the library or choose another model.',true);
    }),true);
    load.dataset.requiresVariant='true'; load.disabled=!variants.length;
    const buttons=el('div',{className:'actions'},load);
    if(modelMore)buttons.append(button('More variants',()=>task(()=>loadTone(selected.id,true))));
    const body=el('div',{className:'t3k-details-body'},el('h3',{textContent:selected.title}),el('p',{className:'t3k-creator'},image(selected.user?.avatar_url,'t3k-avatar'),el('span',{textContent:T.credit(selected)+' · '+selected.gear+' · '+String(selected.format).toUpperCase()})),el('p',{className:'hint',textContent:selected.description||''}));
    details.replaceChildren(el('div',{className:'t3k-detail-head'},image(selected.images?.[0],'t3k-cover'),body),el('label',{},el('span',{className:'inputlabel',textContent:'Choose a file'}),picker),buttons);
    details.scrollIntoView({block:'nearest'});
  }
  d.showModal(); renderTabs(); render();
  setStatus(T.clientId()?'Choose Browse TONE3000 to sign in and select a tone.':'Add your publishable client ID to get started.');
  return d;
}
