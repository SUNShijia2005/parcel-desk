'use strict';
const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const D = ParcelDrafts;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const money = value => Number(value).toLocaleString(language === 'en' ? 'en-US' : 'zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2});
const sample = 'SHIP24_SAMPLE_DELIVERED_000';
const titles = {
  documents:['寄件文件', 'Shipping documents'],
  summary:['寄件准备清单', 'Shipping checklist'],
  knowledge:['寄件帮助', 'Shipping help'],
  evaluation:['项目与评估', 'Project and testing']
};
const paths = {
  workspace:'/', rates:'/shipping', tracking:'/tracking', documents:'/documents',
  summary:'/checklist', knowledge:'/help', evaluation:'/project'
};
const pageHeadings = {workspace:'landing-title', rates:'shipping-title', tracking:'tracking-title'};
const progressSteps = {
  details:['包裹信息','Parcel details','rates'], service:['选渠道','Choose a line','rates'],
  documents:['寄件文件','Documents','documents'], summary:['准备清单','Checklist','summary']
};
const tr = (zh, en) => language === 'en' ? en : zh;
// The AI model settings are for whoever runs the site: they show only when the page is opened as /?settings
// (the staff console links there), never to customers.
const SETTINGS_MODE = new URLSearchParams(location.search).has('settings');
// How the agent worked out each reply (tools called, company rules used, sources, why a reply was replaced) is for whoever
// runs the site and for the project demo, not for customers: open /?trace to show it in this browser tab, /?trace=0 to hide it.
const TRACE_MODE = (() => {
  const asked = new URLSearchParams(location.search).get('trace');
  try {
    if (asked !== null) sessionStorage.setItem('parcel-trace', asked === '0' ? '' : '1');
    return sessionStorage.getItem('parcel-trace') === '1';
  } catch { return asked !== null && asked !== '0'; }
})();
// The company's own line: sea freight China → US, luggage by air US → China. A FedEx service chosen earlier
// keeps the FedEx invoice flow (null here).
function companyMode() {
  const selected = task?.selected_service;
  if (selected) return ['sea', 'air'].includes(selected.kind) ? selected.kind : null;
  return task?.fields?.direction === 'us_cn' ? 'air' : 'sea';
}
function seaMode() { return companyMode() === 'sea'; }
const COMPANY_TITLES = {sea:{documents:['收件人与货品', 'Recipient and items']}, air:{documents:['寄件人、收件人与货品', 'Pickup, recipient and items']}};
const COMPANY_STEPS = {
  sea:{service:['选渠道', 'Choose a line', 'rates'], documents:['收件人与货品', 'Recipient and items', 'documents']},
  air:{service:['选渠道', 'Choose a line', 'rates'], documents:['寄件人、收件人与货品', 'Pickup, recipient and items', 'documents']}
};
const fieldLabels = {origin_province:'起运省市', destination_country:'目的地国家', destination_city:'目的地城市', destination_state:'州代码', destination_zip:'邮编', goods:'货品', weight_kg:'实际重量', length_cm:'长度', width_cm:'宽度', height_cm:'高度', budget_cny:'预算', deadline:'期望送达', residential:'住宅属性', oda_tier:'偏远地区档位', fuel_percent:'燃油比例', items:'货品明细', sender_name:'寄件人姓名', sender_address:'寄件人地址', sender_phone:'寄件人电话', sender_email:'寄件人邮箱', recipient_email:'收件人邮箱', recipient_name:'收件人姓名', recipient_address:'收件人地址', recipient_phone:'收件人电话', currency:'币种', country_of_origin:'原产地', invoice_total:'发票合计', destination:'目的地', direction:'寄件方向', declared_value_usd:'申报价值', tax_category:'进口税类别'};
const serviceNames = {IE:'国际经济', IP:'国际优先', IPE:'国际优先特快'};
const forms = {rates: $('rate-form'), documents: $('document-form')};
let task, health, busy = false, currentView = 'workspace', drafts = {}, storageAvailable = true;
let lastMessageKey = '', knowledgeLoaded = false, evaluationLoaded = false;
let helpData = null, helpSources = {}, helpMatches = null, weightResult = null;
const expandedHelpGroups = new Set(), HELP_PREVIEW = 3;
let disabledByBusy = [], modelSettings = null, chatPending = false;
// A sent chat message shows at once with a typing indicator; the reply that comes back is then typed out.
let sentMessage = null, revealFrom = null;
let language = storageGet('parcel-language') === 'en' ? 'en' : 'zh';
// Prices follow the reader: RMB in Chinese, US dollars in English. A pick is remembered per language,
// so choosing ¥ on the Chinese page never makes the English page open in RMB (the old shared key is ignored).
const currencyKey = () => 'parcel-currency-' + language;
const currencyChoice = () => ['CNY', 'USD'].includes(storageGet(currencyKey())) ? storageGet(currencyKey()) : null;
const displayCurrency = () => currencyChoice() || (language === 'en' ? 'USD' : 'CNY');
const currencySign = code => code === 'USD' ? '$' : '¥';
// An amount from a FedEx table in `native` currency, shown in the chosen one at the quote's own rate.
function shownPrice(amount, native, rate) {
  const want = displayCurrency(), original = currencySign(native) + money(amount);
  if (native === want || !rate) return {text:original, original, converted:false};
  const value = native === 'USD' ? amount * rate : amount / rate;
  return {text:currencySign(want) + money(value), original, converted:true};
}
function currencyToggle() {
  return '<span class="currency-toggle" role="group" aria-label="' + tr('显示币种', 'Currency') + '">' +
    ['CNY', 'USD'].map(code => '<button type="button" data-currency="' + code + '" aria-pressed="' + (displayCurrency() === code) + '">' +
      currencySign(code) + ' ' + (code === 'CNY' ? tr('人民币', 'CNY') : tr('美元', 'USD')) + '</button>').join('') + '</span>';
}
var priceData = null, priceTab = 'sea', priceZone = 'east', calcGoods = 'general', calcResult = null, calcLanguage = null;
let historyRows = [], drawerTrigger, sampleTracking, inlineCollapsed = false;
// Shipping form helpers (defined near the end of this file).
let regions = null, destinationTimer = 0, destinationSeq = 0, lastDestination = null;
const units = {weight:'kg', size:'cm'};
// Stored kg/cm keep three decimals for exact unit round trips; people see at most two.
function kgText(value) { return String(Math.round(Number(value) * 100) / 100); }
const smallScreen = window.matchMedia('(max-width: 670px)');
const wideShipping = window.matchMedia('(min-width: 991px)');
const assistant = $('assistant-drawer');
const translations = [
  ['[data-en]', 'textContent', 'en'],
  ['[data-placeholder-en]', 'placeholder', 'placeholderEn'],
  ['[data-aria-en]', 'aria-label', 'ariaEn']
].flatMap(([selector, key, source]) => all(selector).map(element => ({
  element, key, en:element.dataset[source], zh:key === 'textContent' ? element.textContent : element.getAttribute(key)
})));

function applyLanguage() {
  document.documentElement.lang = tr('zh-CN', 'en');
  for (const {element, key, en, zh} of translations) {
    if (key === 'textContent') element.textContent = tr(zh, en);
    else element.setAttribute(key, tr(zh, en));
  }
  $('language').textContent = tr('EN', '中文');
  $('language').lang = tr('en', 'zh-CN');
  $('language').setAttribute('aria-label', tr('Switch to English', '切换到中文'));
  updatePageHeading(currentView);
  buildPlaceLists();
  if (task) {
    renderMessages(); renderDraftStatus(); renderQuote(); renderChecks(); renderTracking(); renderProgress(); renderSummary();
    renderHistory(); renderHandoff();
    renderAssistantShipment();
    renderRateHints();
  }
  if (modelSettings) renderModelSettings();
  renderHelp();
  renderPrices();
}
$('language').onclick = () => {
  language = tr('en', 'zh');
  storageSet('parcel-language', language);
  applyLanguage();
};
applyLanguage();

function storageGet(key) { try { return localStorage.getItem(key); } catch { storageAvailable = false; return null; } }
function storageSet(key, value) { try { localStorage.setItem(key, value); return true; } catch { storageAvailable = false; return false; } }
function storageRemove(key) { try { localStorage.removeItem(key); } catch { storageAvailable = false; } }
function draftStorage() { try { return localStorage; } catch { storageAvailable = false; return null; } }
function draftKey(kind) { return `parcel-draft-v2:${task.id}:${kind}`; }
function toast(message, error = false) {
  $('toast').textContent = message; $('toast').className = 'visible' + (error ? ' error' : '');
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { $('toast').className = ''; }, error ? 9000 : 4500);
}
function formError(kind, message) {
  const element = $(kind === 'rates' ? 'rate-error' : kind === 'documents' ? 'document-error' : kind === 'calc' ? 'calc-error' : 'tracking-error');
  element.textContent = message || ''; element.hidden = !message;
  // Destination conflicts name the "Ship to" fields; mark them so the user sees where to look.
  if (kind === 'rates' && message && message.includes('寄到哪里')) markRateField('destination_city', '');
}
async function api(path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), path === '/api/chat' ? 190000 : path === '/api/track' ? 75000 : 15000);
  try {
    const response = await fetch(path, {signal:controller.signal, ...(body !== undefined ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {})});
    // A proxy or crashed server can answer with non-JSON; keep the status-based message.
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (data.task) { task = data.task; render(); }
      throw new Error(response.status === 409 ? tr('另一个页面更新了任务。已保留本页草稿，请核对冲突字段后重新填写。', 'Another page updated this shipment. Your draft is kept; check the marked fields and fill them in again.') : errorText(data.error) || tr('请求未完成，请稍后重试。', 'That did not go through. Please try again.'));
    }
    return data;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error(tr('请求超时，草稿仍保留。请重新载入任务核对保存状态后再试。', 'The request timed out; your draft is kept. Reload the shipment and try again.'));
    if (error instanceof TypeError) throw new Error(tr('暂时连不上本地服务，草稿仍保留。请确认服务已启动后重试。', 'Cannot reach the local service; your draft is kept. Make sure it is running and try again.'));
    throw error;
  } finally { clearTimeout(timer); }
}
function setBusy(on, label) {
  busy = on; $('busy-status').hidden = !on || chatPending;
  $('chat-pending').hidden = !on || !chatPending || sentMessage != null;
  $('busy-status').textContent = on ? label : '';
  $('service-panel').setAttribute('aria-busy', String(on && !chatPending));
  if (on) {
    disabledByBusy = [];
    lockNewControls();
  } else {
    disabledByBusy.forEach(el => { if (el.isConnected) el.disabled = false; }); disabledByBusy = [];
  }
}
function lockNewControls() {
  const controls = all('[data-mutation], form input, form select, form textarea, #import-invoice, #import-packing, #task-history, #add-item, #use-goods, .remove-item, #discard-rates, #discard-documents').filter(el => !el.disabled);
  // Chat updates the saved task. The user can keep editing the form draft while it runs.
  const locked = controls.filter(el => !chatPending || !el.matches('#rate-form input, #rate-form select'));
  locked.forEach(el => { el.disabled = true; });
  disabledByBusy.push(...locked);
}
async function run(label, operation, errorKind) {
  if (busy) { toast(tr('正在处理上一步，请稍候。', 'Still working on the last step, one moment.')); return; }
  if (errorKind) formError(errorKind, '');
  setBusy(true, label);
  try { await operation(); }
  catch (error) { const message = errorText(error.message); if (errorKind) formError(errorKind, message); toast(message, true); }
  finally { setBusy(false); renderDraftStatus(); }
}
function normalizeItem(item) {
  const out = {};
  for (const key of companyMode() ? ['description','quantity','unit_price'] : ['description','quantity','packing_quantity','unit_price','hs_code']) {
    const value = item[key];
    out[key] = ['quantity','packing_quantity','unit_price'].includes(key) ? (value === '' || value == null ? null : Number(value)) : String(value ?? '');
  }
  return out;
}
function savedValues(kind) {
  const values = {};
  for (const element of forms[kind].elements) {
    if (!element.name) continue;
    let value = task.fields[element.name];
    if (value == null || value === '') value = {destination_country:'US', oda_tier:'unknown', direction:'cn_us'}[element.name] ?? documentDefault(element.name);
    values[element.name] = value;
  }
  if (kind === 'documents') values.items = (task.fields.items?.length ? task.fields.items : suggestedItems()).map(normalizeItem);
  return values;
}
// Sensible starting values so people don't have to invent an invoice number or look up a country code.
// Item lines from the shipment's contents: in the customer's words for sea freight, in English on a FedEx invoice.
function suggestedItems() {
  return (task?.suggested_items || []).map(item => ({...item, description:companyMode() ? item.description : item.description_en || item.description}));
}
function documentDefault(name) {
  const today = new Date().toLocaleDateString('sv-SE'), f = task?.fields || {}, reverse = f.direction === 'us_cn';
  // What the shipment already says about the two places, so nobody types the city, state or ZIP twice.
  const usPlace = [/[\u4e00-\u9fff]/.test(f.destination_city || '') ? '' : f.destination_city, [f.destination_state, f.destination_zip].filter(Boolean).join(' ')].filter(Boolean).join(', ');
  const places = {[reverse ? 'sender_address' : 'recipient_address']:usPlace || null, [reverse ? 'recipient_address' : 'sender_address']:f.origin_province || null};
  if (name in places) return places[name];
  if (companyMode()) return null;
  return {invoice_number:'INV-' + today.replaceAll('-', '') + '-' + String(task?.id || '').slice(-4).toUpperCase(),
    ship_date:today, currency:'USD', country_of_origin:task?.fields?.direction === 'us_cn' ? null : 'CN'}[name] ?? null;
}
function fill(form, values) {
  for (const element of form.elements) {
    if (!element.name) continue;
    const value = values[element.name] == null ? '' : String(values[element.name]);
    if (element.value !== value) element.value = value;
  }
  syncPhoneViews();
}
// Phone numbers: a country-code menu plus the number; the stored field holds both, e.g. "+1 617-555-0123".
const PHONE_CODES = ['+86', '+1'];
function syncPhoneViews() {
  for (const box of document.querySelectorAll('[data-phone]')) {
    const stored = forms.documents.elements[box.dataset.phone].value.trim();
    const code = PHONE_CODES.find(prefix => stored.startsWith(prefix)) || '';
    const number = code ? stored.slice(code.length).trim() : stored;
    const select = box.querySelector('.phone-code'), input = box.querySelector('.phone-number');
    if (input.value.trim() !== number) input.value = number;
    select.value = code || (!number ? box.dataset.defaultCode : /^1\d{10}$/.test(number.replace(/\D/g, '')) ? '+86' : '+1') || '+1';
    phoneExample(box);
  }
}
// The example number follows the country code chosen beside it.
function phoneExample(box) {
  box.querySelector('.phone-number').placeholder = box.querySelector('.phone-code').value === '+86'
    ? tr('例如 13800000000', 'e.g. 13800000000') : tr('例如 617-555-0123', 'e.g. 617-555-0123');
}
function storePhone(box) {
  const number = box.querySelector('.phone-number').value.trim();
  forms.documents.elements[box.dataset.phone].value = number ? box.querySelector('.phone-code').value + ' ' + number : '';
}
for (const box of document.querySelectorAll('[data-phone]')) {
  for (const part of box.querySelectorAll('select, input')) {
    part.addEventListener('input', () => storePhone(box));
    part.addEventListener('change', () => { storePhone(box); phoneExample(box); });
  }
}
function collect(form) {
  const out = {};
  for (const element of form.elements) if (element.name) {
    const value = element.value.trim();
    out[element.name] = value === '' ? null : element.type === 'number' ? Number(value) : element.name === 'residential' ? value === 'true' : value;
  }
  return out;
}
function readItems() {
  return [...$('item-rows').rows].map(row => normalizeItem(Object.fromEntries([...row.querySelectorAll('input')].map(el => [el.dataset.field, el.value]))))
    .filter(row => Object.values(row).some(value => value !== null && value !== ''));
}
function formValues(kind) {
  const values = collect(forms[kind]); if (kind === 'documents') values.items = readItems(); return values;
}
function dirty(kind) { return !!drafts[kind]; }
function rememberDraft(kind) {
  if (!task) return;
  const base = drafts[kind]?.base || savedValues(kind), values = formValues(kind);
  if (Object.keys(D.changedFields(base, values)).length) {
    drafts[kind] = {base:D.clone(base), values};
    if (!D.saveDraft(draftStorage(), draftKey(kind), drafts[kind])) storageAvailable = false;
  } else { delete drafts[kind]; storageRemove(draftKey(kind)); }
  renderDraftStatus();
  if (kind === 'rates') { renderQuote(); renderProgress(); renderAssistantShipment(); }
  else { clearFieldErrors(); renderChecks(); }
}
function restoreDrafts() {
  drafts = {};
  for (const kind of Object.keys(forms)) {
    const record = D.loadDraft(draftStorage(), draftKey(kind));
    if (record && Object.keys(D.changedFields(record.base, record.values)).length) drafts[kind] = record;
  }
}
function discardDraft(kind) {
  delete drafts[kind]; storageRemove(draftKey(kind)); formError(kind, ''); render();
  toast(tr('本页已恢复为任务中保存的内容。', 'This page is back to the saved details.'));
}
function fieldsForSave(kind) {
  let patch = {};
  if (drafts[kind]) {
    const merge = D.mergeDraft(drafts[kind].base, formValues(kind), savedValues(kind));
    if (merge.conflicts.length) throw new Error(tr('任务中的这些字段也已改变：' + merge.conflicts.map(k => fieldLabels[k] || k).join('、') + '。草稿已保留，请核对或放弃本页修改后重填。', 'These fields also changed in the saved shipment: ' + merge.conflicts.map(k => fieldName(k)).join(', ') + '. Your draft is kept; check them or discard this page\'s changes.'));
    patch = merge.patch;
  }
  // Pre-filled values count as unchanged in the draft, so send them the first time they are saved.
  if (kind === 'documents') {
    for (const element of forms.documents.elements) {
      const name = element.name, saved = task.fields[name], shown = element.value?.trim();
      if (name && documentDefault(name) != null && (saved == null || saved === '') && shown && !(name in patch)) patch[name] = shown;
    }
    if (!task.fields.items?.length && !('items' in patch)) { const items = readItems(); if (items.length) patch.items = items; }
  }
  return patch;
}
async function action(path, body = {}, committedKind) {
  const data = await api(path, {id:task.id, version:task.version, ...body});
  if (committedKind) { delete drafts[committedKind]; storageRemove(draftKey(committedKind)); }
  task = data.task; render(); updateCurrentHistory(); return data.output;
}

function viewForPath() {
  return Object.keys(paths).find(view => paths[view] === location.pathname) || 'workspace';
}
function updatePageHeading(view) {
  if (titles[view]) $('page-title').textContent = tr(...(COMPANY_TITLES[companyMode()]?.[view] || titles[view]));
  document.title = view === 'workspace' ? 'Parcel Desk'
    : $(pageHeadings[view] || 'page-title').textContent + ' · Parcel Desk';
}
function showActiveResults() {
  $('quote-output').hidden = !task?.quote;
  // The demo parcel shows only after "看一个示例"; otherwise the results area waits for a real number.
  $('tracking-output').hidden = !(sampleTracking || task?.tracking);
}
// Leaving the home page, it fades away first; every page after the first one rises in.
let leavingHome = false;
function go(view, focus = false, updateHistory = true) {
  if (!Object.hasOwn(paths, view)) return;
  if (currentView === 'workspace' && view !== 'workspace' && hasEnteredHome && !reducedMotion.matches) {
    if (leavingHome) return;
    leavingHome = true;
    $('view-workspace').classList.add('view-leave');
    setTimeout(() => { $('view-workspace').classList.remove('view-leave'); leavingHome = false; switchView(view, focus, updateHistory); }, 170);
    return;
  }
  switchView(view, focus, updateHistory);
}
function switchView(view, focus, updateHistory) {
  const previous = currentView;
  if (updateHistory && location.pathname !== paths[view]) history.pushState(null, '', paths[view]);
  currentView = view;
  for (const section of all('main > .view, .secondary-pages > .view')) {
    section.classList.toggle('active', section.id === 'view-' + view);
  }
  if (previous && previous !== view && !reducedMotion.matches) {
    const entering = $('view-' + view);
    entering.classList.remove('view-enter'); void entering.offsetWidth; entering.classList.add('view-enter');
    // Remove the class when the animation ends, and in any case shortly after, so a page never stays hidden.
    const settle = () => entering.classList.remove('view-enter');
    entering.addEventListener('animationend', settle, {once:true});
    clearTimeout(entering.enterTimer); entering.enterTimer = setTimeout(settle, 600);
  }
  // Documents and the checklist are later steps of shipping, so "寄件" stays highlighted there.
  const navView = ['documents', 'summary'].includes(view) ? 'rates' : view;
  for (const nav of all('.nav')) {
    const active = nav.dataset.view === navView;
    nav.classList.toggle('active', active);
    if (active) nav.setAttribute('aria-current', 'page');
    else nav.removeAttribute('aria-current');
  }
  $('page-title').hidden = !titles[view];
  $('task-progress').hidden = !['documents', 'summary'].includes(view);
  $('back-to-shipping').hidden = view !== 'documents';
  $('back-to-documents').hidden = view !== 'summary';
  updatePageHeading(view);
  // The chat's next-step button and starter questions depend on the page, so the messages are drawn again.
  if (task && previous !== view) renderMessages();
  // Coming back to the home page, the sections below the first screen rise in again as you scroll.
  if (view === 'workspace' && previous && previous !== 'workspace') all('[data-reveal]').forEach(element => element.classList.remove('revealed'));
  if (view === 'workspace' && !hasEnteredHome) {
    $('view-workspace').classList.add('landing-enter');
    hasEnteredHome = true;
  }
  syncFlight();
  syncAssistantPlacement();
  // The empty-chat greeting, starter questions and input hint depend on the page.
  if (task) { if (!task.messages?.length) renderMessages(); renderHandoff(); }
  if (view === 'summary' && task) renderSummary();
  if (view === 'knowledge' && !knowledgeLoaded) loadHelp().catch(error => toast(error.message, true));
  if (view === 'evaluation' && !evaluationLoaded) loadEvaluation().catch(error => toast(error.message, true));
  if (focus) {
    window.scrollTo(0, 0);
    $(pageHeadings[view] || 'page-title').focus({preventScroll:true});
  }
}
function revealResult(id) {
  const result = $(id);
  const view = id === 'quote-output' ? 'rates' : 'tracking';
  if (result.hidden || view !== currentView) return;
  result.focus({preventScroll:true});
  result.scrollIntoView({block:'start'});
}

const scene = $('landing-scene');
const flight = scene.querySelector('animateMotion');
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
let hasEnteredHome = false, flightStarted = false, sceneVisible = true;
function syncFlight() {
  if (typeof flight.beginElement !== 'function') return;
  const play = currentView === 'workspace' && sceneVisible && !document.hidden && !reducedMotion.matches;
  scene.classList.toggle('flight-playing', play);
  if (play) {
    scene.unpauseAnimations();
    if (!flightStarted) {
      flight.beginElement();
      flightStarted = true;
    }
  } else {
    scene.pauseAnimations();
  }
}
if ('IntersectionObserver' in window) {
  const observer = new IntersectionObserver(([entry]) => {
    sceneVisible = entry.isIntersecting;
    syncFlight();
  });
  observer.observe(scene);
}
reducedMotion.addEventListener('change', syncFlight);
document.addEventListener('visibilitychange', syncFlight);

const pointerMotion = window.matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)');
for (const button of all('.landing-action')) {
  const resetPosition = () => {
    button.style.removeProperty('--magnet-x');
    button.style.removeProperty('--magnet-y');
  };
  button.addEventListener('pointermove', event => {
    if (!pointerMotion.matches || event.pointerType !== 'mouse') return;
    const rect = button.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width - .5;
    const y = (event.clientY - rect.top) / rect.height - .5;
    const ratio = 4 / Math.max(.5, Math.hypot(x, y));
    button.style.setProperty('--magnet-x', x * ratio + 'px');
    button.style.setProperty('--magnet-y', y * ratio + 'px');
  });
  button.addEventListener('pointerleave', resetPosition);
  button.addEventListener('blur', resetPosition);
  pointerMotion.addEventListener('change', resetPosition);
}
function syncDrawer() {
  const modal = smallScreen.matches && !assistant.hidden && !assistant.classList.contains('assistant-inline');
  for (const el of all('body > header, body > main, body > footer, .skip-link')) el.inert = modal;
  assistant.setAttribute('role', modal ? 'dialog' : 'complementary');
  if (modal) assistant.setAttribute('aria-modal', 'true');
  else assistant.removeAttribute('aria-modal');
  for (const button of all('[data-ask]')) button.setAttribute('aria-expanded', String(!assistant.hidden));
}
// On the shipping and documents pages the assistant sits beside the form on wide screens.
const ASSISTANT_SLOTS = {rates:['shipping-assistant', 'shipping-ask'], documents:['documents-assistant', 'documents-ask'], summary:['summary-assistant', 'summary-ask']};
// Where the chat was scrolled to. Moving the panel to another page's slot resets its scroll, so it is put back:
// at the bottom if the customer was at the bottom (the latest message), else where they left it.
let chatScroll = {top:0, atBottom:true};
$('messages').addEventListener('scroll', () => {
  const box = $('messages');
  if (box.clientHeight) chatScroll = {top:box.scrollTop, atBottom:box.scrollHeight - box.scrollTop - box.clientHeight < 40};
});
function restoreChatScroll() {
  const box = $('messages');
  if (box.clientHeight) box.scrollTop = chatScroll.atBottom ? box.scrollHeight : chatScroll.top;
}
function syncAssistantPlacement() {
  const slot = ASSISTANT_SLOTS[currentView];
  const inline = false;  // the chat always floats; see updateChatFab
  const wasInline = assistant.classList.contains('assistant-inline');
  if (inline && assistant.parentElement !== $(slot[0])) {
    $(slot[0]).append(assistant);
    document.body.classList.remove('drawer-open');
  } else if (!inline && wasInline) {
    document.body.append(assistant);
  }
  assistant.classList.toggle('assistant-inline', inline);
  assistant.hidden = inline ? inlineCollapsed : !document.body.classList.contains('drawer-open');
  for (const [, ask] of Object.values(ASSISTANT_SLOTS)) $(ask).hidden = inline && ask === slot[1] && !inlineCollapsed;
  renderAssistantShipment();
  syncDrawer();
  restoreChatScroll();
  if (typeof updateChatFab === 'function') updateChatFab();
}
function openAssistant(trigger) {
  if (!assistant.hidden) { $('chat-message').focus(); return; }
  drawerTrigger = trigger;
  if (assistant.classList.contains('assistant-inline')) inlineCollapsed = false;
  else document.body.classList.add('drawer-open');
  syncAssistantPlacement();
  $('messages').scrollTop = $('messages').scrollHeight;
  $('chat-message').focus({preventScroll:true});
}
// The chat is a floating window on every page, opened from the Customer service button fixed at the bottom
// right (and the other Customer service buttons). The button shows whenever the chat is closed.
function updateChatFab() { $('chat-fab').hidden = !assistant.hidden; }
$('chat-fab').onclick = () => openAssistant($('chat-fab'));
function closeAssistant() {
  const inline = assistant.classList.contains('assistant-inline');
  if (inline) inlineCollapsed = true;
  else document.body.classList.remove('drawer-open');
  syncAssistantPlacement();
  if (drawerTrigger?.offsetParent) drawerTrigger.focus({preventScroll:true});
  else if (inline) $(ASSISTANT_SLOTS[currentView][1]).focus({preventScroll:true});
  else $('main').focus({preventScroll:true});
  drawerTrigger = null;
}
smallScreen.addEventListener('change', syncDrawer);
wideShipping.addEventListener('change', syncAssistantPlacement);
function renderAssistantShipment() {
  const panel = $('assistant-shipment');
  panel.hidden = currentView !== 'rates' || !task;
  if (panel.hidden) return;
  const field = formValues('rates');
  const dimensions = [field.length_cm, field.width_cm, field.height_cm];
  const chinaSide = [tr('中国大陆','Mainland China'), field.origin_province].filter(Boolean).join(' · ');
  const usSide = [tr('美国','United States'), field.destination_city, field.destination_state, field.destination_zip].filter(Boolean).join(' · ');
  const usCn = field.direction === 'us_cn';
  // Two compact rows so the conversation keeps most of the panel.
  const parcel = [field.goods, field.weight_kg == null ? '' : kgText(field.weight_kg) + ' kg',
    dimensions.every(value => value != null) ? dimensions.map(kgText).join(' × ') + ' cm' : ''].filter(Boolean).join(' · ');
  const values = [
    [tr('路线', 'Route'), (usCn ? usSide : chinaSide) + ' → ' + (usCn ? chinaSide : usSide)],
    [tr('包裹', 'Parcel'), parcel]
  ];
  $('assistant-shipment-values').innerHTML = values.map(([label, value]) =>
    '<dt>' + label + '</dt><dd>' + esc(value || '—') + '</dd>').join('');
}
// Under each AI reply: which tools the agent called this turn, with what, and what came back.
const TOOL_NAMES = {update_shipment:['修改寄件单', 'Update shipment'], estimate_rates:['计算运费', 'Estimate rates'], search_rules:['检索资料', 'Search rules'],
  check_documents:['核对单证', 'Check documents'], track_demo:['查询物流', 'Track parcel'], company_rules:['公司规则', 'Company rules'], fill_form:['填写表格', 'Fill the form'], shipment_status:['查寄件进度', 'Shipment status'],
  relevance_guardrail:['范围护栏触发', 'Relevance guardrail tripped'], jailbreak_guardrail:['防套取护栏触发', 'Jailbreak guardrail tripped']};
function argText(args) {
  return Object.entries(args || {}).map(([key, value]) => key + '=' + (typeof value === 'string' ? '"' + value + '"' : value)).join(', ');
}
function traceHtml(m) {
  if (!TRACE_MODE) return '';
  const steps = m.trace || [];
  const who = m.mode === 'model' ? tr('AI 模型', 'AI model') : m.mode === 'guardrail' ? tr('护栏', 'Guardrail') : tr('本机流程', 'Local workflow');
  // A model answer with no tool call is shown too, so it is clear nothing was looked up or calculated.
  if (!steps.length) return m.mode === 'model' ? '<p class="agent-trace solo"><span class="trace-who">' + esc(who) + '</span>' +
    tr('直接回答，未调用工具', 'Answered directly, no tool called') + '</p>' : '';
  const chain = steps.map(step => tr(...(TOOL_NAMES[step.tool] || [step.tool, step.tool]))).join(' → ');
  return '<details class="agent-trace' + (m.mode === 'guardrail' ? ' tripped' : '') + '"><summary><span class="trace-who">' + esc(who) + '</span>' + esc(chain) + '</summary><ol>' +
    steps.map(step => '<li><code>' + esc(step.tool) + '(' + esc(argText(step.arguments)) + ')</code>' +
      (step.summary_zh ? '<span>' + esc(tr(step.summary_zh, step.summary_en)) + '</span>' : '') +
      (step.duration_ms ? '<small>' + Math.round(step.duration_ms) + ' ms</small>' : '') + '</li>').join('') +
    '</ol>' + (m.model_error ? '<p class="trace-note">' + tr('模型这轮没有完成，已改用本机流程。', 'The model did not finish this turn; the local workflow answered.') + '</p>' : '') + '</details>';
}
function refs(rows) {
  return TRACE_MODE && rows?.length ? '<details class="references"><summary>' + tr('查看依据（' + rows.length + '）', 'Sources (' + rows.length + ')') + '</summary><div class="source-chips">' + rows.map(d => '<a target="_blank" rel="noopener noreferrer" href="' + esc(d.source_url) + '">' + esc(d.title || d.id) + (d.page ? ' · p.' + esc(d.page) : '') + ' ↗</a>').join('') + '</div></details>' : '';
}
// Models sometimes answer in Markdown; show it as plain, readable text instead of ### and ** marks.
function replyHtml(text) {
  return String(text ?? '').split('\n').map(line => {
    const plain = line.replace(/^\s{0,3}#{1,6}\s+/, '').replace(/^\s*(?:[-*_]\s*){3,}$/, '').replace(/^(\s*)[*+-]\s+/, '$1• ');
    return esc(plain).replace(/\*\*(.+?)\*\*|__(.+?)__/g, (m, a, b) => '<strong>' + (a || b) + '</strong>')
      .replace(/(^|[^*\w])\*(?!\s)([^*]+?)\*(?!\w)/g, '$1$2').replace(/`([^`]+)`/g, '$1');
  }).join('\n').replace(/\n{3,}/g, '\n\n').trim();
}
function renderMessages() {
  const messages = task.messages || [], previousScroll = $('messages').scrollTop;
  const key = task.id + ':' + messages.length;
  $('quick-questions').hidden = messages.length > 0;
  // Starter questions and the input hint follow the page the customer is on.
  const onDocuments = currentView === 'documents', onSummary = currentView === 'summary', onHome = currentView === 'workspace';
  all('[data-home-question]').forEach(button => { button.hidden = !onHome; });
  all('[data-ship-question]').forEach(button => { button.hidden = onDocuments || onSummary || onHome; });
  all('[data-summary-question]').forEach(button => { button.hidden = !onSummary || button.dataset.summaryQuestion !== (companyMode() || 'sea'); });
  all('[data-doc-question]').forEach(button => { button.hidden = !onDocuments || button.dataset.docQuestion !== (companyMode() || 'sea'); });
  // Under the newest reply: a button to the page where the shipment's next step is done, when that is another page.
  // Only when the conversation is about the shipment's progress: the reply changed details or checked documents, the
  // shipment moved on a step with it, or the customer asked what comes next (or just said ok). Not for tracking or chat.
  const lastReply = messages.map(m => m.role).lastIndexOf('assistant'), status = task.status;
  const reply = messages[lastReply] || {}, asked = String(messages[lastReply - 1]?.role === 'user' ? messages[lastReply - 1].text : '');
  const earlier = messages.slice(0, Math.max(lastReply, 0)).filter(m => m.role === 'assistant' && m.status_key).pop();
  const aboutProgress = reply.intent !== 'tracking' && (['update', 'documents'].includes(reply.intent) ||
    Boolean(reply.status_key && earlier && reply.status_key !== earlier.status_key) ||
    /\b(?:next|what now|now what|then what|ok(?:ay)?|yes|sure|done)\b|下一步|接下来|然后呢|然后|怎么办|好的|好了|填好了|可以了/i.test(asked));
  const nextStep = aboutProgress && status && !status.done && status.view && status.view !== currentView && !handoffOpen()
    ? '<button type="button" class="next-step-button" data-next-view="' + esc(status.view) + '">' +
      esc(tr('下一步：' + status.next_zh, 'Next: ' + status.next_en)) + ' <span aria-hidden="true">→</span></button>'
    // Already on the Shipping page with rates shown: the next step is the line list below the form.
    : aboutProgress && status && status.key === 'choose' && currentView === 'rates' && task.quote && !handoffOpen()
      ? '<button type="button" class="next-step-button" data-next-quotes>' + esc(tr('在下方选一个渠道', 'Choose a line below')) + ' <span aria-hidden="true">↓</span></button>' : '';
  $('messages').innerHTML = (messages.length || sentMessage ? messages.map((m, index) => {
    if (m.role === 'system') return '<div class="message system"><span>' + esc(tr(m.text, m.text_en || m.text)) + '</span></div>';
    if (m.role === 'agent') return '<div class="message agent"><div class="message-body"><div class="agent-label">' +
      esc(!m.agent || m.agent === '客服' ? tr('客服', 'Agent') : tr('客服 ', 'Agent ') + m.agent) + '</div><div class="message-text">' + esc(m.text) + '</div></div></div>';

    const changes = m.changes?.length ? '<div class="change-box">' + tr('已更新：', 'Updated: ') + m.changes.map(c =>
      esc(fieldName(c.field, c.label)) + ' ' + (c.before == null || c.before === '' ? '' : esc(c.before) + ' → ') + esc(c.after ?? '—')
    ).join(' · ') + ' <button type="button" class="text-button" data-form-updates>' +
      tr('查看表单', 'View form') + ' →</button></div>' : '';
    const sq = m.scenario?.quote || {}, sp = amount => shownPrice(amount, sq.currency === 'USD' ? 'USD' : 'CNY', sq.exchange?.usd_cny).text;
    const scenario = m.scenario?.differences?.length ? '<div class="scenario-box"><b>' + tr('情景比较', 'What-if comparison') + '</b>' + m.scenario.differences.map(d => '<div>' + esc(d.service) + tr('：', ': ') + sp(d.after) + tr('（', ' (') + (d.delta < 0 ? tr('减少 ', 'down ') : tr('增加 ', 'up ')) + sp(Math.abs(d.delta)) + tr('）', ')') + '</div>').join('') + '</div>' : '';
    // A failed AI turn tells the customer what to do next; the technical reason is shown only with /?trace.
    // A program check that rejected the model's reply is not a failure: the answer above came from the rules.
    const checked = /意图不一致|未执行本轮|已改用|编造/.test(m.model_error || '');
    // When a program check replaced the AI's reply, the answer shown is the right one: customers are not told about it.
    const connection = m.role === 'assistant' && m.model_error && !handoffOpen() && (!checked || TRACE_MODE)
      ? '<div class="message-connection"' + (TRACE_MODE ? ' title="' + esc(m.model_error) + '"' : '') + '><span>' + (checked
          ? tr('程序检查没有采用 AI 的回答，上面是按公司规则和工具结果给出的答案。还有问题可以', 'A program check replaced the AI\u2019s reply; the answer above comes from the company rules and tools. For more help,')
          : tr('AI 助手这次没答好，上面是系统的简要结果。可以换个说法再问，或者', 'The AI assistant could not answer fully; above is the basic result. Try asking another way, or')) + ' </span><button class="text-button" type="button" data-human>' + tr('转人工', 'talk to a person') + '</button></div>'
      : m.role === 'assistant' && m.connection_required && SETTINGS_MODE ? '<div class="message-connection"><button class="text-button" type="button" data-model-settings>' + tr('启用 AI 对话', 'Turn on AI chat') + '</button></div>' : '';
    return '<div class="message ' + (m.role === 'user' ? 'user' : '') + '"><div class="message-body"><div class="message-text">' + (m.role === 'user' ? esc(m.text) : replyHtml(m.text)) + '</div>' + connection + changes + scenario + (index === lastReply ? nextStep : '') +
      // A tracking number sent in the chat: one tap tracks it on the Tracking page.
      // A parcel that has not arrived: one tap opens a chat with a person.
      (m.role === 'assistant' && m.offer_human && !handoffOpen() ? '<button type="button" class="next-step-button" data-human>' +
        esc(tr('转人工', 'Talk to a person')) + ' <span aria-hidden="true">→</span></button>' : '') +
      (m.role === 'assistant' && m.track_number ? '<button type="button" class="next-step-button" data-track-number="' + esc(m.track_number) + '">' +
        esc(tr('查询 ', 'Track ') + m.track_number) + ' <span aria-hidden="true">→</span></button>' : '') +
      (m.role === 'assistant' ? traceHtml(m) : '') + refs(m.citations) + '</div></div>';
  }).join('') : '<div class="message"><div class="message-body"><div class="message-text">' + (currentView === 'documents'
    ? (companyMode() === 'air'
      ? tr('把美国取件地址、国内收件人，或者货品的数量和每件价值（人民币）直接发给我，我帮你填进表格。', 'Send me the US pickup address, the recipient in China, or your items with quantities and values in RMB, and I will fill in the form.')
      : tr('把收件人的姓名、电话、地址，或者货品的数量和价格直接发给我，我帮你填进表格。货品用中文说就行。', 'Send me the recipient’s name, phone and address, or your items with quantities and prices, and I will fill in the form.'))
    : currentView === 'workspace'
      ? tr('运费、能不能寄、怎么寄，都可以问我。', 'Ask me about prices, what you can ship, or how it works.')
    : currentView === 'summary'
      ? (companyMode() === 'air'
        ? tr('付款、约上门取件、称重后多退少补，这些都可以问我。', 'Ask me about paying, booking the pickup, or settling up after weighing.')
        : tr('付款、寄到仓库、称重后多退少补，这些都可以问我。', 'Ask me about paying, sending to the warehouse, or settling up after weighing.'))
    : tr('你打算从哪儿寄到哪儿？', 'Where are you shipping from and to?')) + '</div></div></div>') + (sentMessage
    ? '<div class="message user"><div class="message-body"><div class="message-text">' + esc(sentMessage) + '</div></div></div>' +
      (handoffOpen() ? '' : '<div class="message"><div class="message-body typing" role="status" aria-label="' + tr('正在回复', 'Replying') + '"><span></span><span></span><span></span></div></div>')
    : '');
  const container = $('messages'), latest = container.lastElementChild;
  if (!container.clientHeight) { lastMessageKey = key; return; }
  if (sentMessage) { container.scrollTop = container.scrollHeight; lastMessageKey = key; return; }
  if (revealFrom != null) { const from = revealFrom; revealFrom = null; if (messages.length > from) revealReply(container, messages, from); }
  // Start a new answer where its text begins, including on short screens.
  container.scrollTop = key !== lastMessageKey && latest
    ? container.scrollTop + latest.getBoundingClientRect().top - container.getBoundingClientRect().top - 10
    : previousScroll;
  lastMessageKey = key;
}
// Types out the newest assistant reply that arrived after message index `from`. Only the look changes: the whole
// reply has already passed the program checks before it reaches the page.
function revealReply(container, messages, from) {
  let index = -1;
  for (let i = messages.length - 1; i >= from; i--) if (messages[i].role === 'assistant') { index = i; break; }
  const body = index >= 0 && container.children[index]?.querySelector('.message-body');
  const textBox = body?.querySelector('.message-text');
  if (!textBox || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const nodes = [], walker = document.createTreeWalker(textBox, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) nodes.push({node:walker.currentNode, text:walker.currentNode.nodeValue});
  const total = nodes.reduce((sum, n) => sum + n.text.length, 0);
  if (!total) return;
  nodes.forEach(n => { n.node.nodeValue = ''; });
  const extras = [...body.children].filter(child => child !== textBox);
  extras.forEach(child => child.classList.add('reveal-wait'));
  // About 60 characters a second for short replies; long ones finish within about 4 seconds.
  const perFrame = Math.max(1, Math.ceil(total / 240));
  let shown = 0;
  const step = () => {
    if (!textBox.isConnected) return;
    shown = Math.min(total, shown + perFrame);
    let left = shown;
    for (const n of nodes) { const take = Math.min(left, n.text.length); n.node.nodeValue = n.text.slice(0, take); left -= take; }
    if (shown < total) requestAnimationFrame(step);
    else extras.forEach(child => child.classList.remove('reveal-wait'));
  };
  requestAnimationFrame(step);
}
// Human handoff: the customer's side of chats answered from the staff console (/agent).
let handoffTimer = 0;
const handoffOpen = () => ['waiting', 'active'].includes(task?.handoff?.status);
function renderHandoff() {
  const bar = $('handoff-bar'); if (!bar || !task) return;
  const h = task.handoff || {};
  bar.innerHTML = h.status === 'waiting'
    ? '<span>' + tr('正在等待人工客服…', 'Waiting for an agent…') + '</span><button type="button" class="text-button" data-end-handoff>' + tr('回到 AI 助手', 'Back to AI') + '</button>'
    : h.status === 'active'
    ? '<span>' + tr('客服 ' + esc(h.agent || '') + ' 正在为你服务', esc(h.agent || 'An agent') + ' is helping you') + '</span><button type="button" class="text-button" data-end-handoff>' + tr('结束人工', 'End chat') + '</button>'
    : '<button type="button" class="text-button" data-human>' + tr('转人工', 'Talk to a person') + '</button>';
  bar.classList.toggle('live', handoffOpen());
  $('chat-message').placeholder = handoffOpen() ? tr('发消息给客服…', 'Message the agent…')
    : currentView === 'documents' ? tr('发收件人地址或货品，我帮你填', 'Send the recipient or items to fill in') : tr('你想寄什么？', 'What are you shipping?');
  clearInterval(handoffTimer);
  if (handoffOpen()) handoffTimer = setInterval(pollHandoff, 3000);
}
async function pollHandoff() {
  if (!task || busy || !handoffOpen()) return;
  try {
    const latest = await api('/api/task?id=' + encodeURIComponent(task.id));
    if (latest.id !== task.id) return;
    const before = (task.messages || []).length + ':' + task.handoff?.status + ':' + task.handoff?.updated_at;
    const after = (latest.messages || []).length + ':' + latest.handoff?.status + ':' + latest.handoff?.updated_at;
    if (before === after) return;
    // Agent replies do not change the task version, so only the chat is refreshed; form drafts stay as they are.
    task.messages = latest.messages; task.handoff = latest.handoff;
    renderMessages(); renderHandoff();
    if (latest.messages?.at(-1)?.role === 'agent' && !assistant.contains(document.activeElement))
      toast(tr('客服回复了你', 'The agent replied'));
  } catch {}
}
document.addEventListener('click', event => {
  if (event.target.closest('[data-retrack]')) {
    const number = (sampleTracking || task.tracking)?.tracking_number;
    if (number) { $('tracking-number').value = number; $('tracking-form').requestSubmit(); }
    return;
  }
  const currency = event.target.closest('[data-currency]');
  if (currency) {
    storageSet(currencyKey(), currency.dataset.currency);
    renderQuote(); renderMessages(); renderSummary();
    return;
  }
  if (event.target.closest('[data-human]')) {
    if (busy) return;
    // The agent replies in the chat, so make sure it is open.
    if (assistant.hidden) openAssistant(event.target.closest('[data-human]'));
    chatPending = true;
    run(tr('正在转接…', 'Connecting…'), () => action('/api/chat', {message:tr('转人工', 'Talk to a person')})).finally(() => { chatPending = false; $('chat-pending').hidden = true; });
  } else if (event.target.closest('[data-end-handoff]')) {
    // "Back to AI" appears where "Talk to a person" was: a second tap within two seconds is ignored, not taken as ending the chat.
    const since = Date.now() - Date.parse(task?.handoff?.requested_at || 0);
    if (busy || since < 2000) return;
    run(tr('正在结束…', 'Ending…'), () => action('/api/handoff/end', {}));
  }
});
function renderDraftStatus() {
  if (!task) return;
  $('discard-rates').hidden = !dirty('rates');
  for (const kind of Object.keys(forms)) {
    const element = $(kind === 'rates' ? 'rate-draft-status' : 'document-draft-status');
    if (!drafts[kind]) { element.textContent = ''; continue; }
    const merged = D.mergeDraft(drafts[kind].base, drafts[kind].values, savedValues(kind));

    const conflict = merged.conflicts.map(key => fieldName(key)).join(', ');
    element.textContent = merged.conflicts.length
      ? tr('请核对冲突字段：', 'Review conflicting fields: ') + conflict
      : storageAvailable ? tr('草稿已保留', 'Draft saved locally') : tr('草稿尚未保存', 'Draft not saved');
  }
}
function itemRow(item = {}) {
  const row = document.createElement('tr');
  const columns = companyMode()
    ? [['description', tr('品名', 'Item')], ['quantity', tr('数量', 'Quantity')],
       ['unit_price', seaMode() ? tr('单价（美元）', 'Unit price (USD)') : tr('每件价值（元）', 'Value each (CNY)')]]
    : [['description', '货品描述'], ['quantity', '发票数量'], ['packing_quantity', '装箱数量'], ['unit_price', '单价'], ['hs_code', 'HS 编码']];
  row.innerHTML = columns.map(([key, label]) => '<td><input aria-label="' + esc(label) + '" data-field="' + key + '" ' +
    (key === 'unit_price' ? 'type="number" min="0.01" step="' + (companyMode() === 'air' ? '1' : '.01') + '"' : ['quantity', 'packing_quantity'].includes(key) ? 'type="number" min="1" step="1"' : 'type="text"') +
    (key === 'description' && companyMode() ? ' placeholder="' + tr('例如 T恤', 'e.g. T-shirt') + '"' : '') + ' value="' + esc(item[key] ?? '') + '"></td>').join('') +
    '<td><button type="button" class="remove-item" aria-label="' + tr('删除货品行', 'Remove item') + '">×</button></td>';
  row.querySelector('button').onclick = () => { row.remove(); rememberDraft('documents'); };
  $('item-rows').append(row);
}
function clearFieldErrors(root = forms.documents) {
  root.querySelectorAll('.field-error').forEach(el => el.remove());
  root.querySelectorAll('.field-invalid').forEach(el => { el.classList.remove('field-invalid'); el.removeAttribute('aria-invalid'); });
}
function issueElement(issue) {
  if (issue.field === 'items') return $('item-rows').querySelector('[data-field="description"]') || $('add-item');
  if (issue.item_index != null) return $('item-rows').rows[issue.item_index]?.querySelector('[data-field="' + CSS.escape(issue.field || 'description') + '"]');
  return forms.documents.querySelector('[name="' + CSS.escape(issue.field || '') + '"]');
}
function renderChecks() {
  clearFieldErrors();
  if (dirty('documents')) { $('document-output').innerHTML = '<div class="draft-status">' + tr('单证有未保存修改，保存并检查后显示最新核对结果。', 'You have unsaved changes; save and check to see the latest result.') + '</div>'; return; }
  const check = task.checks;
  if (!check) { $('document-output').innerHTML = ''; return; }
  const sea = ['sea', 'air'].includes(check.kind);
  const headline = sea ? (!check.issues.length ? (check.kind === 'air' ? tr('寄件人、收件人和货品清单已填好', 'Pickup, recipient and items are complete') : tr('收件人和货品清单已填好', 'Recipient and items are complete')) : tr('需要修正 ' + check.issues.length + ' 项', check.issues.length + ' to fix'))
    : (!check.issues.length ? tr('基础字段和数量、金额核对通过', 'Fields, quantities and amounts check out') : tr('需要修正 ' + check.issues.length + ' 项信息', check.issues.length + ' to fix'));
  $('document-output').innerHTML = '<article class="card check-result ' + (!check.issues.length ? 'good' : '') + '"><div class="card-head"><h2>' + headline + '</h2><span class="pill">' + (sea ? tr('申报合计 ', 'Declared ') : tr('合计 ', 'Total ')) + money(check.calculated_total) + ' ' + esc(check.currency || '') + '</span></div>' + check.issues.map((issue, i) => '<button class="issue" data-issue="' + i + '">↳ ' + esc(issueText(issue)) + '</button>').join('') + '<p class="quote-note">' + tr('寄出前还要做：', 'Before shipping: ') + check.review_items.map(item => esc(REVIEW_PLAIN[item] ? tr(...REVIEW_PLAIN[item]) : item)).join(tr('；', '; ')) + tr('。', '.') + '</p><button class="button secondary" data-go="summary">' + tr('查看准备清单 →', 'View checklist →') + '</button></article>';
  check.issues.forEach(issue => {
    const elements = [issueElement(issue)];
    for (const field of issue.related_fields || []) {
      if (issue.item_index != null) elements.push($('item-rows').rows[issue.item_index]?.querySelector('[data-field="' + CSS.escape(field) + '"]'));
    }
    [...new Set(elements.filter(Boolean))].forEach(el => {
      el.classList.add('field-invalid'); el.setAttribute('aria-invalid','true');
      const message = document.createElement('span'); message.className = 'field-error'; message.textContent = issueText(issue); el.after(message);
    });
  });
}
const englishFields = {
  origin_province:'Origin', destination_country:'Destination country', destination_city:'City',
  destination_state:'State', destination_zip:'ZIP code', goods:'Contents', weight_kg:'Weight',
  length_cm:'Length', width_cm:'Width', height_cm:'Height', budget_cny:'Budget', deadline:'Arrival date',
  residential:'Address type', oda_tier:'Remote area tier', fuel_percent:'Fuel surcharge', items:'Items',
  sender_name:'Sender name', sender_address:'Sender address', sender_phone:'Sender phone', sender_email:'Sender email', recipient_email:'Recipient email',
  recipient_name:'Recipient name', recipient_address:'Recipient address', recipient_phone:'Recipient phone',
  currency:'Currency', country_of_origin:'Country of origin', inbound_tracking:'Courier numbers to the warehouse', invoice_total:'Invoice total', destination:'Destination', direction:'Direction', declared_value_usd:'Declared value', tax_category:'Import tax category'
};
function fieldName(key, fallback) {
  return tr(fallback || fieldLabels[key], englishFields[key]) || fallback || fieldLabels[key] || key;
}
// FedEx's published typical transit times (business days; exact times come from FedEx).
const TRANSIT = {
  cn_us:{IPE:['FedEx 称通常 1–3 个工作日，中午前送到', 'FedEx says usually 1–3 business days, by midday'], IP:['FedEx 称通常 1–2 个工作日，当天下班前送到', 'FedEx says usually 1–2 business days, by end of day'], IE:['FedEx 称通常 4–5 个工作日', 'FedEx says usually 4–5 business days']},
  us_cn:{IPE:['FedEx 称通常 1–3 个工作日，中午前送到', 'FedEx says usually 1–3 business days, by midday'], IP:['FedEx 称通常 1–3 个工作日', 'FedEx says usually 1–3 business days'], IE:['FedEx 称通常 4–6 个工作日', 'FedEx says usually 4–6 business days']}
};
function transitText(option, usd) {
  if (option.transit) return tr(option.transit.zh, option.transit.en);
  const row = TRANSIT[usd ? 'us_cn' : 'cn_us'][option.service]; return row ? tr(...row) : '';
}
function serviceName(code, fallback = code) {
  return tr(serviceNames[code], {IE:'International Economy', IP:'International Priority', IPE:'International Priority Express'}[code]) || fallback;
}
const REVIEW_PLAIN = {
  '用国内快递寄到仓库':['用国内快递寄到仓库', 'send the parcel to the warehouse by domestic courier'],
  '寄出后填上国内快递单号':['寄出后填上国内快递单号', 'add the domestic courier number once sent'],
  '仓库称重后多退少补':['仓库称重后多退少补', 'the warehouse weighs it and the difference is settled'],
  '进口人信息与适用文件要求':['问一下 FedEx 收件人那边是否需要额外资料', 'ask FedEx whether the recipient needs to provide anything else'],
  'HS 编码、签字与最终申报信息':['打印发票后签字，HS 编码可以请 FedEx 帮忙确认', 'sign the printed invoice; FedEx can help confirm HS codes']
};
const PENDING_PLAIN = {
  '税费、清关服务费及其他特殊费用':'关税、进口税和清关费（另外收）',
  '取件偏远地区资格':'取件地址偏远时，可能加收取件费',
  '账户价格资格与当前服务覆盖':'这是 FedEx 公开优惠价，实际以 FedEx 给你的报价为准',
  '住宅地址属性':'送到住宅（不是公司）可能加收住宅派送费',
  '派送偏远地区档位及住宅费适用性':'送到住宅（不是公司）可能加收住宅派送费',
  '当期燃油附加费':'燃油附加费（按当周比例另加，可能占运费不小的一部分）',
  '需求附加费（如有）':'旺季附加费（如有）',
  '中国境内派送偏远地区附加费':'收件地址在中国偏远地区时，可能加收派送费',
  '清关服务费（视货品而定）':'清关服务费（看寄的是什么）',
  '中国进口税':'中国进口税',
  '中国进口税类别':'中国进口税类别'
};
// This project leaves remote areas out, so their pending notes are not listed.
const REMOTE_PENDING = new Set(['取件偏远地区资格', '中国境内派送偏远地区附加费']);
const shownPending = list => (list || []).filter(item => !REMOTE_PENDING.has(item));
function pendingCost(label) {
  if (language !== 'en') return PENDING_PLAIN[label] || (label.startsWith('收件邮编') ? '填上收件邮编，价格会更准' : label.includes('的时效要求') ? '能不能在 ' + (label.match(/\d{4}-\d{2}-\d{2}/)?.[0] || '期望日期') + ' 前送到，需要问 FedEx' : label);
  return {
    '税费、清关服务费及其他特殊费用':'Duties, taxes and clearance fees',
    '取件偏远地区资格':'Remote pickup surcharge',
    '账户价格资格与当前服务覆盖':'Account eligibility and service coverage',
    '住宅地址属性':'Residential address classification',
    '派送偏远地区档位及住宅费适用性':'Residential delivery surcharge',
    '当期燃油附加费':'Current fuel surcharge',
    '需求附加费（如有）':'Demand surcharge, if any',
    '中国境内派送偏远地区附加费':'Remote delivery surcharge in China',
    '清关服务费（视货品而定）':'Clearance service fees, depending on contents',
    '中国进口税':'China import tax',
    '中国进口税类别':'China import tax category'
  }[label] || (label.startsWith('申报价值超过') ? 'Declared value over the CNY 2,000 personal-item limit' : null) || (label.startsWith('收件邮编') ? 'Recipient ZIP code' : label.includes('的时效要求') ? 'Delivery by ' + (label.match(/\d{4}-\d{2}-\d{2}/)?.[0] || 'the requested date') : label);
}
function costName(component) {
  if (language !== 'en') return component.label;
  if (component.source === 'inbound') return 'US inbound processing fee';
  if (component.source === 'fuel') return 'Fuel surcharge (at ' + (component.label.match(/[\d.]+%/)?.[0] || '') + ')';
  if (component.source === 'remote') return component.label.includes('住宅')
    ? 'US residential delivery' : 'Remote delivery surcharge (' + (component.label.match(/ [ABC]/)?.[0]?.trim() || '') + ')';
  return 'Base charge';
}
function importTaxCard(tax) {
  const head = '<article class="tax-card"><h3>' + tr('中国进口税（估算）', 'China import tax (estimate)') + '</h3>';
  if (!tax) return head + '<p>' + tr('在上面“更多选项”里填申报价值后显示。', 'Enter a declared value under “More options” above to see it.') + '</p></article>';
  const value = '<p>' + tr('申报价值 ', 'Declared value ') + '$' + money(tax.declared_usd) + tr(' ≈ ¥', ' ≈ ¥') + money(tax.declared_cny) + '</p>';
  let body;
  if (tax.rate_percent == null) body = '<p>' + tr('请选择进口税类别。', 'Choose an import tax category.') + '</p>';
  else body = '<p>' + tr('税率 ', 'Rate ') + tax.rate_percent + '%' +
    tr(' · 税额约 ¥', ' · tax ≈ ¥') + money(tax.tax_cny) + '</p><p class="tax-total">' +
    (tax.waived ? tr('50 元以下免征', 'Waived (CNY 50 or less)') : tr('预计应缴 ¥', 'Estimated tax ¥') + money(tax.payable_cny)) + '</p>';
  const limit = tax.over_limit ? '<p class="hint-warn">' + tr('超过个人物品限值 2000 元，可能需按货物报关或退运。',
    'Over the CNY 2,000 personal-item limit; may need to clear as goods or be returned.') + '</p>' : '';
  return head + value + body + limit + '</article>';
}
// The company's own sea freight comes first; FedEx below it is only a reference price.
function seaBlock(quote) {
  const s = quote.sea; if (!s) return '';
  const rate = quote.exchange?.usd_cny;
  const title = '<h3 class="sea-title">' + tr('海运', 'Sea freight') +
    (s.simulated ? ' <span class="pill amber" title="' + esc(tr(s.source, s.source_en)) + '">' + tr('模拟公司', 'Simulated company') + '</span>' : '') + '</h3>';
  const ask = '<p class="sea-book"><button type="button" class="button secondary compact" data-human>' + tr('转人工', 'Talk to a person') + '</button></p>';
  const wrap = body => '<section class="sea-block">' + title + body + '</section>';
  if (s.status === 'needs_input') return wrap('<p class="sea-summary">' + tr('填好重量、箱子尺寸和收件城市或邮编后，这里显示海运价格。', 'Enter the weight, box size and US city or ZIP to see sea prices.') + '</p>');
  if (s.status !== 'estimated') {
    const en = {refused:'Sea freight does not carry loose or spare batteries, controlled knives, or flammable or explosive goods.',
      not_served:'Sea freight does not deliver to Alaska, Hawaii or Puerto Rico.',
      ask:'Boxes with a longest side of 240 cm or more, or a girth of 320 cm or more, are not carried.'}[s.status] || s.message;
    return wrap('<p class="form-error">' + esc(tr(s.message, en)) + '</p>' + ask);
  }
  const sensitive = s.goods_class === 'sensitive';
  const why = sensitive && s.goods_words?.length ? tr('（品名里有“' + s.goods_words.join('、') + '”）', ' (contents mention ' + s.goods_words.join(', ') + ')') : '';
  const weightNote = s.charged_kg > s.billable_kg ? tr('（不足 12 kg 按 12 kg 收）', ' (under 12 kg is charged as 12 kg)')
    : s.volume_kg > s.actual_kg ? tr('（箱子较大，按体积重）', ' (charged by box size)') : '';
  const summary = '<p class="sea-summary">' + tr('寄到 ', 'To ') + esc(tr(s.zone_zh, s.zone_en)) + ' · ' + (sensitive ? tr('敏货', 'sensitive goods') : tr('普货', 'general goods')) + esc(why) +
    ' · ' + tr('计费 ', 'charged ') + kgText(s.charged_kg) + ' kg' + weightNote + '</p>';
  const extra = s.surcharges.reduce((sum, row) => sum + row.amount, 0);
  const rows = s.options.map(option => {
    const price = shownPrice(option.total, 'CNY', rate);
    const basis = option.per_kg + tr(' 元/kg × ', ' CNY/kg × ') + kgText(s.charged_kg) + ' kg' + (extra ? tr(' + 尺寸附加费 ', ' + size surcharge ') + extra + tr(' 元', ' CNY') : '');
    return '<article class="quote-row sea-row' + (task.selected_service?.service === option.code ? ' selected' : '') + '"><div class="quote-main"><h3 class="service-name">' + esc(tr(option.zh, option.en)) +
      '<small class="transit">' + esc(tr(option.transit_zh, option.transit_en)) + '</small><small class="eta">' + esc(etaText(option.eta_from, option.eta_to)) + '</small></h3><div class="price">' + price.text +
      '<small>' + esc(price.converted ? tr('原价 ', 'Quoted ') + price.original : basis) + '</small></div>' +
      '<button type="button" class="button secondary" data-select="' + esc(option.code) + '" data-mutation' + (dirty('rates') ? ' disabled' : '') + '>' +
      (task.selected_service?.service === option.code ? tr('已选 ✓', 'Selected ✓') : tr('选这个渠道', 'Choose this line')) + '</button></div></article>';
  }).join('');
  const surcharges = s.surcharges.length ? '<p class="hint-warn">' + tr('尺寸附加费：', 'Size surcharges: ') + s.surcharges.map(row => esc(tr(row.zh, row.en)) + ' +¥' + row.amount).join(tr('；', '; ')) + '</p>' : '';
  const notes = '<details class="advanced sea-notes"><summary>' + tr('注意', 'Notes') + '</summary><ul>' +
    '<li>' + tr('这类渠道收：', 'This line carries: ') + esc(sensitive ? tr(s.goods_rules.sensitive_zh, s.goods_rules.sensitive_en || s.goods_rules.sensitive_zh) : tr(s.goods_rules.general_zh, s.goods_rules.general_en || s.goods_rules.general_zh)) + '</li>' +
    '<li>' + tr('不收：', 'Not carried: ') + esc(tr(s.goods_rules.refused_zh, s.goods_rules.refused_en || s.goods_rules.refused_zh)) + '</li>' +
    '<li>' + esc(tr(s.compensation_zh, s.compensation_en)) + '</li>' +
    (s.rule_notes || []).map(note => '<li>' + esc(tr(note.zh, note.en)) + '</li>').join('') +
    '</ul></details>';
  return wrap(summary + '<div class="quote-list">' + rows + '</div>' + surcharges + notes);
}
// The company's own China → US air lines (air express via FedEx Hong Kong, air dedicated line), right after its sea lines.
function usAirBlock(quote) {
  const a = quote.us_air; if (!a || a.status === 'needs_input' || a.status === 'refused') return '';
  const rate = quote.exchange?.usd_cny;
  const title = '<h3 class="sea-title">' + tr('空运', 'Air freight') +
    (a.simulated ? ' <span class="pill amber" title="' + esc(tr(a.source, a.source_en)) + '">' + tr('模拟公司', 'Simulated company') + '</span>' : '') + '</h3>';
  const sensitive = a.goods_class === 'sensitive';
  const why = sensitive && a.goods_words?.length ? tr('（品名里有“' + a.goods_words.join('、') + '”）', ' (contents mention ' + a.goods_words.join(', ') + ')') : '';
  const summary = '<p class="sea-summary">' + tr('比海运快，按', 'Faster than sea; ') + (sensitive ? tr('敏货', 'sensitive goods') : tr('普货', 'general goods')) + tr('收', '') + esc(why) +
    tr(' · 快递按 长×宽×高/5000、专线按 /6000 算体积重', ' · volume weight L×W×H/5000 for express, /6000 for the dedicated line') + '</p>';
  const rows = a.options.map(option => {
    const price = shownPrice(option.total, 'CNY', rate);
    const chosen = task.selected_service?.service === option.code;
    const transit = tr(option.transit_zh, option.transit_en) + (option.duties_included ? tr(' · 包税', ' · duties included') : '');
    return '<article class="quote-row sea-row' + (chosen ? ' selected' : '') + '"><div class="quote-main"><h3 class="service-name">' + esc(tr(option.zh, option.en)) +
      '<small class="transit">' + esc(transit) + '</small><small class="eta">' + esc(etaText(option.eta_from, option.eta_to)) + '</small></h3><div class="price">' + price.text +
      '<small>' + esc(price.converted ? tr('原价 ', 'Quoted ') + price.original : tr(option.basis_zh, option.basis_en)) + '</small></div>' +
      '<button type="button" class="button secondary" data-select="' + esc(option.code) + '" data-mutation' + (dirty('rates') ? ' disabled' : '') + '>' +
      (chosen ? tr('已选 ✓', 'Selected ✓') : tr('选这个渠道', 'Choose this line')) + '</button></div></article>';
  }).join('') + (a.unavailable || []).map(row => '<article class="quote-row sea-row unavailable"><div class="quote-main"><h3 class="service-name">' + esc(tr(row.zh, row.en)) +
      '<small class="transit">' + esc(tr(row.reason_zh, row.reason_en)) + '</small></h3></div></article>').join('');
  const lines = [...new Map(a.options.map(option => [option.line, option])).values()];
  const notes = '<details class="advanced sea-notes"><summary>' + tr('注意', 'Notes') + '</summary><ul>' +
    '<li>' + tr('这类渠道收：', 'This line carries: ') + esc(sensitive ? tr(a.goods_rules.sensitive_zh, a.goods_rules.sensitive_en || a.goods_rules.sensitive_zh) : tr(a.goods_rules.general_zh, a.goods_rules.general_en || a.goods_rules.general_zh)) + '</li>' +
    '<li>' + tr('不收：', 'Not carried: ') + esc(tr(a.goods_rules.refused_zh, a.goods_rules.refused_en || a.goods_rules.refused_zh)) + '</li>' +
    lines.map(option => '<li>' + esc(tr(option.compensation_zh, option.compensation_en)) + '</li>').join('') +
    (a.rule_notes || []).map(note => '<li>' + esc(tr(note.zh, note.en)) + '</li>').join('') +
    '</ul></details>';
  return '<section class="sea-block">' + title + summary + '<div class="quote-list">' + rows + '</div>' + notes + '</section>';
}
// The company's luggage-by-air line for US → China comes first; FedEx below it is only a reference price.
function airBlock(quote) {
  const a = quote.air; if (!a) return '';
  const rate = quote.exchange?.usd_cny;
  const title = '<h3 class="sea-title">' + tr('空运', 'Air freight') +
    ' <span class="pill green">' + tr('免费上门取件', 'Free pickup') + '</span>' +
    (a.simulated ? ' <span class="pill amber" title="' + esc(tr(a.source, a.source_en)) + '">' + tr('模拟公司', 'Simulated company') + '</span>' : '') + '</h3>';
  const ask = '<p class="sea-book"><button type="button" class="button secondary compact" data-human>' + tr('转人工', 'Talk to a person') + '</button></p>';
  const wrap = body => '<section class="sea-block">' + title + body + '</section>';
  if (a.status === 'needs_input') return wrap('<p class="sea-summary">' + tr('填好重量和箱子尺寸后，这里显示回国空运价格。', 'Enter the weight and box size to see prices for luggage home.') + '</p>');
  if (a.status !== 'estimated') return wrap('<p class="form-error">' + esc(tr(a.message, 'These cannot go home in luggage: ' + (a.goods_words || []).join(', ') + '. Chinese customs destroys the whole shipment if found.')) + '</p>' + ask);
  const weightNote = a.volume_kg > a.actual_kg ? tr('（箱子较大，按体积重）', ' (charged by box size)') : '';
  const summary = '<p class="sea-summary">' + esc(tr(a.transit_zh, a.transit_en)) + ' · ' + tr('计费 ' + a.jin + ' 斤（' + kgText(a.jin / 2) + ' kg）', 'charged ' + kgText(a.jin * 1.10231) + ' lb (' + kgText(a.jin / 2) + ' kg)') + weightNote +
    ' · ' + tr('国内包邮到家', 'delivered to the door') + '</p>';
  const extra = a.surcharges.reduce((sum, row) => sum + row.amount, 0);
  const rows = a.options.map(option => {
    const price = shownPrice(option.total, 'CNY', rate);
    const basis = tr(option.basis_zh, option.basis_en) + (option.clearance_fee ? tr(' + 清关费 ', ' + clearance ') + option.clearance_fee : '') +
      tr(' + 保险 ', ' + insurance ') + option.insurance + (extra ? tr(' + 附加费 ', ' + surcharges ') + extra : '');
    const chosen = task.selected_service?.service === option.code;
    return '<article class="quote-row sea-row' + (chosen ? ' selected' : '') + '"><div class="quote-main"><h3 class="service-name">' + esc(tr(option.zh, option.en)) +
      '<small class="transit">' + esc(tr(option.needs_zh, option.needs_en)) + '</small><small class="eta">' + esc(etaText(option.eta_from, option.eta_to)) + '</small></h3><div class="price">' + price.text +
      '<small>' + esc(price.converted ? tr('原价 ', 'Quoted ') + price.original : basis) + '</small></div>' +
      '<button type="button" class="button secondary" data-select="' + esc(option.code) + '" data-mutation' + (dirty('rates') ? ' disabled' : '') + '>' +
      (chosen ? tr('已选 ✓', 'Selected ✓') : tr('选这个渠道', 'Choose this line')) + '</button></div></article>';
  }).join('') + (a.unavailable || []).map(row => '<article class="quote-row sea-row unavailable"><div class="quote-main"><h3 class="service-name">' + esc(tr(row.zh, row.en)) +
      '<small class="transit">' + esc(tr(row.reason_zh, row.reason_en)) + '</small></h3></div></article>').join('');
  const surcharges = a.surcharges.length ? '<p class="hint-warn">' + tr('单箱超出要求，加收：', 'Box over the limits, surcharges: ') + a.surcharges.map(row => esc(tr(row.zh, row.en)) + ' +¥' + row.amount).join(tr('；', '; ')) + '</p>' : '';
  const storage = a.options.find(option => option.storage_zh);
  const notes = '<details class="advanced sea-notes"><summary>' + tr('注意', 'Notes') + '</summary><ul>' +
    '<li>' + esc(tr(a.box_rule_zh, a.box_rule_en)) + '</li>' +
    (storage ? '<li>' + esc(tr(storage.storage_zh, storage.storage_en)) + '</li>' : '') +
    '<li>' + tr('不能寄：', 'Not allowed: ') + esc(tr(a.refused_zh, a.refused_en)) + '</li>' +
    '<li>' + esc(tr(a.compensation_zh, a.compensation_en)) + '</li>' +
    (a.rule_notes || []).map(note => '<li>' + esc(tr(note.zh, note.en)) + '</li>').join('') +
    '</ul></details>';
  return wrap(summary + '<div class="quote-list">' + rows + '</div>' + surcharges + notes);
}
function renderQuote() {
  const quote = task.quote;
  showActiveResults();
  if (!quote) { $('quote-output').replaceChildren(); return; }
  const unsaved = dirty('rates') ? '<p class="draft-status">' +
    tr('表单已修改。重新比较后可选择方案。', 'Shipment edited. Compare rates again to select a service.') + '</p>' : '';
  const usd = quote.currency === 'USD';
  const sea = (seaBlock(quote) + usAirBlock(quote)) || airBlock(quote);
  // With sea freight on the page, FedEx gets its own sub-heading as the reference price.
  const fedexHeading = sea ? '<h3 class="fedex-heading">' + tr('FedEx 国际快递（参考价）', 'FedEx international express (reference)') + '</h3>' : '';
  const heading = '<div class="result-heading"><h2>' + (sea ? tr('运费', 'Shipping rates') : tr('参考运费', 'Reference rates')) + (usd ? tr('（美国 → 中国）', ' (US → China)') : '') + '</h2>' +
    // Quotes saved before rates carried an exchange rate cannot be converted, so they show no currency switch.
    (quote.status === 'estimated' || sea ? (sea ? '' : '<p>' + (quote.exchange?.usd_cny ? '' : (usd ? tr('美元 · ', 'USD · ') : tr('人民币 · ', 'CNY · '))) +
      tr('未含燃油附加费和税费', 'Excludes fuel surcharge and taxes') + '</p>') + (quote.exchange?.usd_cny ? currencyToggle() : '') : '') + '</div>';
  if (quote.status !== 'estimated') {
    const issue = language === 'zh' ? quote.message : quote.missing?.length
      ? 'Required: ' + quote.missing.map(key => fieldName(key)).join(', ')
      : quote.status === 'outside_scope' ? 'This shipment falls outside the published rate coverage.' : 'Confirm eligibility with the carrier before quoting.';
    $('quote-output').innerHTML = heading + unsaved + sea + fedexHeading + '<p class="form-error">' + esc(issue) + '</p>';
    return;
  }
  const weightUnit = usd ? ' lb' : ' kg';
  const weights = [
    [tr('实际重量', 'Actual weight'), usd ? quote.actual_lb : quote.actual_kg],
    [tr('体积重量', 'Dimensional weight'), usd ? quote.dimensional_lb : quote.volumetric_kg],
    [tr('计费重量', 'Billable weight'), usd ? quote.billable_lb : quote.billable_kg]
  ].map(([label, value]) => '<span>' + label + '<strong>' + esc(usd ? value : kgText(value)) + weightUnit + '</strong></span>').join('');
  const native = usd ? 'USD' : 'CNY', rate = quote.exchange?.usd_cny;
  const price = amount => shownPrice(amount, native, rate);
  let converted = false;
  const options = quote.options.map(option => {
    const selected = task.selected_service?.service === option.service;
    const total = price(option.known_subtotal); converted ||= total.converted;
    // The small line shows the other currency: the FedEx original when converted, otherwise an approximate conversion.
    const other = total.converted ? tr('FedEx 原价 ', 'FedEx price ') + total.original
      : rate ? tr('约 ', '≈ ') + currencySign(native === 'USD' ? 'CNY' : 'USD') + money(native === 'USD' ? option.known_subtotal * rate : option.known_subtotal / rate) : '';
    const selectLabel = selected ? tr('已选 ✓', 'Selected ✓') : tr('选择方案', 'Select service');
    const costs = option.components.map(component => '<div class="cost-row"><span>' + esc(costName(component)) +
      '</span><strong>' + price(component.amount).text + '</strong></div>').join('');
    return '<article class="quote-row' + (selected ? ' selected' : '') + '"><div class="quote-main"><h3 class="service-name">' +
      esc(serviceName(option.service, option.name)) + (transitText(option, usd) ? '<small class="transit">' + esc(transitText(option, usd)) + '</small>' : '') + '</h3><div class="price">' + total.text + (other ? '<small>' + esc(other) + '</small>' : '') + '</div>' +
      (sea && !selected ? '' : '<button type="button" class="button secondary" data-select="' + esc(option.service) + '" data-mutation' +
      (dirty('rates') ? ' disabled' : '') + '>' + selectLabel + '</button>') + '</div>' +
      '<details class="advanced"><summary>' + tr('费用明细', 'Breakdown') + '</summary>' + costs +
      (option.budget_status === 'over' ? '<p class="form-error">' + tr('已知费用超出预算', 'Known charges exceed budget') + '</p>' : '') + '</details></article>';
  }).join('');
  $('quote-output').innerHTML = heading + unsaved + sea + fedexHeading + '<div class="weight-summary">' + weights + '</div>' +
    '<div class="quote-list">' + options + '</div>' + 
    (usd ? importTaxCard(quote.import_tax) : '') + '<details class="advanced pending-rates"><summary>' +
    tr('价格里还没算的费用', 'Charges not included yet') + '</summary><ul>' +
    shownPending(quote.pending).map(item => '<li>' + esc(pendingCost(item)) + '</li>').join('') + '</ul></details>';
}
const trackingMilestones = {
  received:['已揽收','Parcel received'], customs_clearance:['清关中','Customs clearance'],
  delivered:['已送达','Delivered'], in_transit:['运输中','In transit'], pending:['等待更新','Pending'],
  out_for_delivery:['正在派送','Out for delivery'], available_for_pickup:['可取件','Ready for pickup'],
  info_received:['已收到运单信息','Label created'], exception:['运输异常','Shipment exception'],
  failed_attempt:['派送未成功','Delivery attempt failed'], failed_delivery:['派送未成功','Delivery failed'],
  return_to_sender:['退回寄件人','Returning to sender'], expired:['查询已过期','Tracking expired'], delayed:['运输延误','Delayed']
};
function trackingStatus(status) {
  return trackingMilestones[status] ? tr(...trackingMilestones[status]) : status || tr('等待更新', 'Awaiting update');
}
function countryName(code) {
  if (!code) return '';
  return /^[A-Z]{2}$/i.test(code) ? new Intl.DisplayNames([tr('zh-CN', 'en')], {type:'region'}).of(code.toUpperCase()) : code;
}
function eventLocation(location) {
  if (typeof location === 'string') return location;
  if (!location) return '';
  const parts = [location.city, location.state || location.subdivision, countryName(location.countryCode || location.country)];
  return [...new Set(parts.filter(value => typeof value === 'string' && value))].join(', ');
}
function transportIcon(service, x, y) {
  const aircraft = /flight|air freight|air cargo|空运/i.test(service || '');
  const vessel = /ocean|sea freight|vessel|海运/i.test(service || '');
  if (!aircraft && !vessel) return '';
  const path = aircraft ? 'M0 9V4l-8-4v-2l8 2v-6a1.5 1.5 0 1 1 3 0v6l8-2v2L3 4v5l3 2v1l-4.5-1-4.5 1v-1Z'
    : 'M-9 0h18l-3 5H-6Zm4-4h10v4H-5Zm2-3h6v3M-9 8q3 2 6 0 3-2 6 0 3 2 6 0';
  return '<g transform="translate(' + x + ' ' + y + ')"><circle r="15" fill="#fffaf8"/><path d="' +
    path + '" fill="none" stroke="#885968" stroke-width="1.35" stroke-linejoin="round"/></g>';
}
// Demo dates follow today so the sample never looks like a parcel lost for a year.
const daysAgo = (days, hour) => { const d = new Date(); d.setDate(d.getDate() - days); d.setHours(hour, 0, 0, 0); return d.toISOString(); };
const previewTracking = {
  tracking_number:'DEMO-2048', status:'in_transit', data_type:'local_visual_demo',
  origin_country:'US', destination_country:'CN',
  events:[
    {statusMilestone:'received', occurrenceDatetime:daysAgo(2, 9), description:['纽约仓库已接收包裹','Parcel received at the New York facility']},
    {statusMilestone:'in_transit', occurrenceDatetime:daysAgo(1, 16), description:['包裹已离开纽约，前往上海','Parcel departed New York for Shanghai']},
    {statusMilestone:'customs_clearance', pending:true},
    {statusMilestone:'out_for_delivery', pending:true}
  ]
};
function renderRouteMap(tracking) {
  const preview = tracking.data_type === 'local_visual_demo';
  const official = tracking.data_type === 'official_synthetic_sample';
  // Country-only markers are approximate and never derived from the shipping form.
  const countryPoints = {CN:[104,35], US:[-99,39], CA:[-106,54], MX:[-102,24], GB:[-2,54], FR:[2,46],
    DE:[10,51], JP:[138,37], AU:[134,-24], KR:[128,36], SG:[104,1], HK:[114,22], IN:[79,23]};
  const countryPoint = code => countryPoints[code?.toUpperCase?.()];
  let first = countryPoint(tracking.origin_country), last = countryPoint(tracking.destination_country);
  let labels = [countryName(tracking.origin_country), countryName(tracking.destination_country)];
  let height = 302, asset = 'world-land', box = '0 0 756 302';
  let project = ([lon, lat]) => [((lon + 382) % 360) * 2.1, (84 - lat) * 302 / 144];
  if (preview) {
    first = [-74.006,40.713]; last = [121.474,31.230];
    labels = [tr('纽约','New York'), tr('上海','Shanghai')];
    box = '186 24 513 222';
  } else if (official) {
    first = [2.518,49.003]; last = [2.352,48.857];
    labels = [tr('鲁瓦西', 'Roissy-en-France'), tr('巴黎', 'Paris')];
    height = 304; asset = 'france-land'; box = '0 0 756 304';
    project = ([lon, lat]) => [(lon + 6) * 756 / 16, (52 - lat) * 304 / 10];
  } else if ([tracking.origin_country, tracking.destination_country].sort().join('-') === 'CN-US') {
    box = '155 14 577 247';
  }
  if (!first || !last || (!official && !preview && tracking.origin_country === tracking.destination_country)) return '';
  const [x1,y1] = project(first).map(Math.round), [x2,y2] = project(last).map(Math.round);
  const curve = official ? 27 : Math.min(67, 22 + Math.abs(x2 - x1) / 13);
  const mx = Math.round((x1 + x2) / 2), my = Math.round((y1 + y2) / 2 - curve);
  const marker = (x,y) => '<g transform="translate(' + x + ' ' + y + ')"><path d="M0 3c-1-2-7-8-7-12a7 7 0 0 1 14 0c0 4-6 10-7 12Z" fill="#a65363" stroke="#fff" stroke-width="1.2"/><circle cx="0" cy="-9" r="2.2" fill="white"/></g>';
  const label = (x,y,value,anchor) => '<text x="' + x + '" y="' + y + '" text-anchor="' + anchor +
    '" fill="#513235" font-size="' + (preview ? 15 : 17) + '" font-weight="700" paint-order="stroke" stroke="#f8f5ed" stroke-width="4">' + esc(value) + '</text>';
  const caption = preview ? tr('示意路线 · 非实时定位', 'Illustrative route · No live location')
    : official ? tr('示例事件地点 · 路线为示意', 'Sample scan locations · Illustrative route')
    : tr('国家位置为近似标记 · 路线为示意，无实时定位', 'Approximate country markers · Illustrative route');
  const plane = preview ? '<use href="#landing-plane-symbol" transform="translate(' + mx + ' ' +
    (Math.round((my + (y1 + y2) / 2) / 2) - 12) + ') rotate(180) scale(.61)" fill="#f9f7f1" stroke="#a65363" stroke-width="2"/>' :
    transportIcon(tracking.service, mx, Math.round((my + (y1 + y2) / 2) / 2));
  return '<figure class="route-map"><svg role="img" aria-label="' + esc(labels.join(' → ') + ' · ' + caption) +
    '" viewBox="' + box + '"><image href="/' + asset + '.svg" width="756" height="' + height + '"/>' +
    '<path d="M' + x1 + ' ' + y1 + ' Q' + mx + ' ' + my + ' ' + x2 + ' ' + y2 +
    '" fill="none" stroke="#af6576" stroke-width="1.8" stroke-dasharray="4 4"/>' +
    marker(x1,y1) + marker(x2,y2) +
    label(x1 + (official ? 13 : 0),y1 + (official ? -13 : 16),labels[0],official ? 'start' : 'middle') +
    label(x2 - (official ? 12 : 0),y2 + (official ? 18 : 17),labels[1],official ? 'end' : 'middle') +
    plane + '</svg></figure>';
}
// Carrier scans arrive in English; common FedEx/UPS/USPS phrases read better translated, with the original kept underneath.
const SCAN_PHRASES = [
  [/^on the way$/i, '运输途中'], [/^in transit$/i, '运输中'], [/^departed fedex location$/i, '已离开 FedEx 站点'],
  [/^arrived at fedex location$/i, '已到达 FedEx 站点'], [/^left fedex origin facility$/i, '已离开 FedEx 始发站'],
  [/^shipment information sent to fedex$/i, '商家已打单，等待 FedEx 揽收'], [/^at local fedex facility$/i, '已到达当地 FedEx 站点'],
  [/^on fedex vehicle for delivery$/i, '派送员正在派送'], [/^out for delivery$/i, '正在派送'], [/^delivered$/i, '已签收'],
  [/^picked up$/i, '已揽收'], [/^label created$/i, '已打单，等待揽收'], [/^departed (?:ups|usps) facility$/i, '已离开转运中心'],
  [/^arrived at (?:ups|usps) facility$/i, '已到达转运中心'], [/^delivery attempted$/i, '派送未成功'], [/^in transit to next facility$/i, '运往下一站']
];
function scanText(status) {
  if (language !== 'zh' || !status) return {main:status || '', original:''};
  const hit = SCAN_PHRASES.find(([pattern]) => pattern.test(status.trim()));
  return hit ? {main:hit[1], original:status} : {main:status, original:''};
}
// "WILLIAMSPORT, MD" → "Williamsport, MD"; two-letter state and country codes stay upper case.
function placeName(location) {
  const text = eventLocation(location);
  return /[a-z]/.test(text) ? text : text.replace(/[A-Z][A-Z']+/g, word => word.length <= 2 ? word : word[0] + word.slice(1).toLowerCase());
}
// "11月27日 周五" / "Fri, November 27": the day and weekday read as two parts.
function dayLabel(value, utc = false) {
  const zone = utc ? {timeZone:'UTC'} : {};
  const date = activityDate(value, {month:'long', day:'numeric', ...zone});
  const weekday = activityDate(value, {weekday:'short', ...zone});
  return date ? (language === 'en' ? weekday + ', ' + date : date + ' ' + weekday) : '';
}
// Ship24 gives a date, a date-time, or a {from, to} range; a midnight-UTC value is a calendar day.
// A carrier's estimated delivery from Ship24: a date, a date and time, or {from, to}. (Not etaText, which is for the
// company's own windows: two functions of one name would let the later one replace this.)
function trackingEtaText(value) {
  if (!value) return '';
  if (typeof value === 'object') {
    const from = trackingEtaText(value.from), to = trackingEtaText(value.to);
    return from && to && from !== to ? from + ' – ' + to : from || to;
  }
  const day = /^\d{4}-\d{2}-\d{2}(?:T00:00:00(?:\.000)?(?:Z|\+00:00))?$/.test(value);
  return day ? dayLabel(value, true) : dayLabel(value) + ' ' + activityDate(value, {hour:'2-digit', minute:'2-digit'});
}
const TRACKING_STAGES = [['info_received', '已打单', 'Label created'], ['in_transit', '运输中', 'In transit'],
  ['out_for_delivery', '派送中', 'Out for delivery'], ['delivered', '已签收', 'Delivered']];
function stageIndex(status) {
  if (status === 'delivered') return 3;
  if (['out_for_delivery', 'available_for_pickup', 'failed_attempt'].includes(status)) return 2;
  if (['in_transit', 'received', 'customs_clearance', 'delayed', 'exception'].includes(status)) return 1;
  return 0;
}
function renderTracking() {
  const tracking = sampleTracking || task.tracking;
  showActiveResults();
  if (!tracking) { $('tracking-output').replaceChildren(); return; }
  const preview = tracking.data_type === 'local_visual_demo';
  const official = tracking.data_type === 'official_synthetic_sample';
  // Newest first whatever order the source used (the demo lists oldest first).
  const when = event => Date.parse(event.occurrenceDatetime) || 0;
  const events = (tracking.events || []).filter(event => !event.pending).sort((a, b) => when(b) - when(a));
  const latestStatus = tracking.status || events[0]?.statusMilestone;
  const issues = ['exception','failed_attempt','failed_delivery','return_to_sender','expired','delayed'];
  const issue = !preview && latestStatus !== 'delivered' && issues.includes(events[0]?.statusMilestone || latestStatus)
    ? '<p class="tracking-alert">' + esc(trackingStatus(events[0]?.statusMilestone || latestStatus)) + tr('：建议点“在线客服”问问，或联系快递公司。', ': ask customer service or contact the carrier.') + '</p>' : '';
  const carrierNames = {fedex:'FedEx', 'us-post':'USPS', ups:'UPS', 'ups-mail-innovations':'UPS Mail Innovations', dhl:'DHL', 'china-post':tr('中国邮政', 'China Post'), 'china-ems':'EMS', sfb2c:tr('顺丰', 'SF Express'), sf:tr('顺丰', 'SF Express')};
  const carriers = (tracking.couriers || []).filter(Boolean).map(code => carrierNames[code] || code).join(' / ');
  const source = preview ? tr('演示数据', 'Demo data') : official ? tr('官方模拟示例', 'Official simulated sample') : '';
  const service = preview ? tr('国际快递', 'International express') : tracking.service || carriers;
  const describe = event => event.description ? {main:tr(...event.description), original:''} : scanText(event.status);
  // Summary: status, the newest scan, the estimate and a four-step progress line.
  const latest = events[0];
  const latestLine = latest ? [activityDate(latest.occurrenceDatetime, {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'}),
    placeName(latest.location), describe(latest).main].filter(Boolean).map(esc).join(' · ') : '';
  const eta = trackingEtaText(tracking.estimated_delivery);
  const stage = stageIndex(latestStatus);
  const progress = '<ol class="trk-progress">' + TRACKING_STAGES.map(([, zh, en], index) =>
    '<li class="' + (index < stage ? 'done' : index === stage ? (stage === TRACKING_STAGES.length - 1 ? 'done reached' : 'current') : '') + '"><span></span>' + tr(zh, en) + '</li>').join('') + '</ol>';
  const ask = '<button type="button" data-ask class="button secondary compact" aria-controls="assistant-drawer" aria-expanded="' + String(!assistant.hidden) + '">' + tr('在线客服', 'Customer service') + '</button>';
  const retrack = !preview && !official ? '<button type="button" class="text-button" data-retrack>' + tr('重新查询', 'Check again') + '</button>' : '';
  const checked = activityDate(tracking.queried_at, {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'});
  const summary = '<section class="trk-summary"><div class="trk-top"><div class="trk-state"><p class="trk-label">' + tr('当前状态', 'Status') + '</p>' +
    '<h2>' + esc(trackingStatus(latestStatus)) + '</h2>' + (latestLine ? '<p class="trk-latest">' + tr('最新：', 'Latest: ') + latestLine + '</p>' : '') + '</div>' +
    '<div class="trk-eta"><p class="trk-label">' + tr('预计送达', 'Estimated delivery') + '</p><strong>' + esc(eta || tr('暂无', 'Not given')) + '</strong>' +
    (eta && !preview ? '<small>' + esc(tr((carriers || '快递公司') + ' 预估', (carriers || 'Carrier') + ' estimate')) + '</small>' : '') + '</div></div>' +
    (preview ? '<p class="tracking-demo-note">' + tr('这是演示包裹，不是你的。在上面输入你的运单号，查看真实物流。', 'This is a demo parcel, not yours. Enter your tracking number above to see real scans.') + '</p>' : '') +
    issue + progress + '<div class="trk-meta">' + (source ? '<span class="pill">' + esc(source) + '</span>' : '') + '<span>' + esc(tracking.tracking_number) + '</span>' +
    (service ? '<span>' + esc(service) + '</span>' : '') + (checked ? '<span>' + tr('查询于 ', 'Checked ') + esc(checked) + '</span>' : '') +
    '<span class="trk-actions">' + retrack + ask + '</span></div></section>';
  // History grouped by day, newest first.
  const groups = [];
  for (const event of events) {
    const day = dayLabel(event.occurrenceDatetime) || tr('时间未知', 'Date unknown');
    if (!groups.length || groups[groups.length - 1].day !== day) groups.push({day, rows:[]});
    groups[groups.length - 1].rows.push(event);
  }
  const history = '<section class="trk-history"><h3>' + tr('物流记录', 'Tracking history') + (events.length ? '<span>' + events.length + tr(' 条', ' scans') + '</span>' : '') + '</h3>' +
    (groups.length ? groups.map(group => '<div class="trk-day"><h4>' + esc(group.day) + '</h4><ol>' + group.rows.map((event, index) => {
      const text = describe(event);
      const time = activityDate(event.occurrenceDatetime, {hour:'2-digit', minute:'2-digit'});
      return '<li class="' + (event === latest ? 'newest' : '') + '"><time>' + esc(time) + '</time><div><strong>' + esc(text.main || trackingStatus(event.statusMilestone)) + '</strong>' +
        (placeName(event.location) ? '<span class="trk-place">' + esc(placeName(event.location)) + '</span>' : '') +
        (text.original ? '<span class="trk-original">' + esc(text.original) + '</span>' : '') + '</div></li>';
    }).join('') + '</ol></div>').join('')
      : '<p class="tracking-empty">' + tr('还没有查到这个单号的物流记录。可能是单号刚生成、快递还没揽收（通常一天内会有记录），也可能是单号填错了。注意：网店的订单号（Order #）不是快递单号，请到发货邮件或订单详情里找 Tracking number（比如 UPS 是 1Z 开头的 18 位）。', 'No scans yet for this number. It may be new and not yet picked up (scans usually appear within a day), or it may be mistyped. Note: a shop\'s order number (Order #) is not a tracking number; look for the tracking number in the shipping email or order details (UPS numbers start with 1Z and have 18 characters).') + '</p>') +
    '</section>';
  // Side: the places the parcel has passed (oldest first), the map only for international routes, and help.
  const places = [...new Set(events.slice().reverse().map(event => placeName(event.location)).filter(Boolean))];
  const map = renderRouteMap(tracking);
  const route = places.length ? '<section class="trk-card"><h3>' + tr('途经地点', 'Route so far') + '</h3><ol class="trk-route">' +
    places.map((place, index) => '<li class="' + (index === places.length - 1 ? 'now' : '') + '">' + esc(place) + (index === places.length - 1 ? '<small>' + tr('最新位置', 'latest') + '</small>' : '') + '</li>').join('') + '</ol></section>' : '';
  const help = '<section class="trk-card trk-help"><h3>' + tr('包裹有问题？', 'Something wrong?') + '</h3><p>' +
    tr('延误、显示异常或一直没更新，可以问问在线客服。', 'Delayed, an exception or no updates? Ask customer service.') + '</p>' + ask +
    ' <button type="button" class="text-button" data-human>' + tr('转人工', 'Talk to a person') + '</button></section>';
  const side = '<aside class="trk-side">' + (map ? '<section class="trk-card trk-map">' + map + '</section>' : '') + route + help + '</aside>';
  $('tracking-output').innerHTML = '<div class="trk">' + summary + '<div class="trk-body">' + history + side + '</div></div>';
}
function renderProgress() {
  const progress = task.progress;
  // On the Shipping page the highlighted step is where the customer is: the parcel details, or choosing a line once
  // rates are shown and none is chosen. Steps already done carry a check mark, as on the later pages.
  const quoted = !dirty('rates') && task.quote?.status === 'estimated';
  const current = quoted && !task.selected_service ? 1 : 0;
  const done = [quoted, quoted && Boolean(task.selected_service), progress?.steps?.[2]?.status === 'complete', Boolean(progress?.ready_for_summary)];
  [...$('shipping-steps').children].forEach((step, index) => {
    step.classList.toggle('current', index === current);
    step.classList.toggle('complete', index !== current && done[index]);
    const number = step.querySelector('span[aria-hidden]');
    if (number) number.textContent = index !== current && done[index] ? '✓' : String(index + 1);
    if (index === current) step.setAttribute('aria-current', 'step');
    else step.removeAttribute('aria-current');
  });
  $('step-quotes').disabled = !task.quote;
  if (!progress) { $('task-progress').replaceChildren(); return; }
  // Same numbered steps as the shipping page, each one a button back to its page.
  $('task-progress').innerHTML = '<ol class="shipping-steps">' + progress.steps.map((step, index) =>
    '<li class="' + esc(step.status) + '"' + (step.status === 'current' ? ' aria-current="step"' : '') + '><span aria-hidden="true">' +
    (step.status === 'complete' ? '✓' : index + 1) + '</span><button type="button" class="text-button" data-go="' + progressSteps[step.id][2] + '">' +
    tr(...(COMPANY_STEPS[progress.mode]?.[step.id] || progressSteps[step.id])) + '</button></li>').join('') + '</ol>';
}
function renderSummary() {
  if (COMPANY_STEPS[task.progress?.mode]) return renderSeaSummary();
  const {selected_service:selected, progress, fields:f} = task;
  const pendingDrafts = dirty('rates') || dirty('documents');
  const chinaSide = f.origin_province || tr('待填写', 'To be filled'), usSide = f.destination_city || f.destination_state || tr('美国', 'United States');
  const route = (f.direction === 'us_cn' ? [usSide, chinaSide] : [chinaSide, usSide]).join(' → ');
  const size = [f.length_cm, f.width_cm, f.height_cm].every(Boolean)
    ? [f.length_cm, f.width_cm, f.height_cm].map(kgText).join(' × ') + ' cm' : '';
  const facts = [f.goods, f.weight_kg ? kgText(f.weight_kg) + ' kg' : '', size].filter(Boolean).map(esc).join(' · ');
  const progressItems = (progress?.steps || []).filter(step => step.id !== 'summary').map(step =>
    '<li>' + (step.status === 'complete' ? '✓ ' : '○ ') + tr(...progressSteps[step.id]) +
    (language === 'zh' ? ' · ' + esc(step.description) : '') + '</li>').join('');
  const pending = task.quote?.pending || [
    tr('服务覆盖、适用价格和最终费用','Service coverage and final charges'),
    tr('清关文件及送达安排','Customs paperwork and delivery arrangements')
  ];
  const draft = pendingDrafts ? '<p class="draft-status">' +
    tr('清单仅显示已保存内容。请先保存草稿再打印。','This checklist shows saved details. Save your drafts before printing.') + '</p>' : '';
  $('summary-output').innerHTML = draft + '<article class="card"><div class="card-head"><h2>' +
    (progress?.ready_for_summary && !pendingDrafts ? tr('寄件信息已整理','Shipment details ready') :
      tr('仍需补齐信息','Details to complete')) + '</h2>' +
    '<button class="button secondary" id="print-summary" data-mutation>' +
    tr('打印清单','Print checklist') + '</button></div>' +
    (task.is_demo ? '<span class="pill amber">' + tr('示例任务','Sample shipment') + '</span>' : '') +
    '<div class="summary-grid"><div><h3>' + tr('包裹与路线','Parcel and route') +
    '</h3><p>' + esc(route) + (f.destination_zip ? ' ' + esc(f.destination_zip) : '') +
    (facts ? '<br>' + facts : '') + '</p><h3>' + tr('参考方案','Selected service') + '</h3>' +
    (selected ? '<p>' + esc(serviceName(selected.service, selected.name)) + ' · ' + (() => {
      const native = selected.currency === 'USD' ? 'USD' : 'CNY';
      const approx = native === 'USD' ? selected.approx_cny : selected.approx_usd;
      const original = currencySign(native) + money(selected.known_subtotal) + ' ' + native;
      return displayCurrency() !== native && approx != null ? currencySign(displayCurrency()) + money(approx) + ' ' + displayCurrency() + '（' + original + '）' : original;
    })() + '</p>' :
      '<button class="text-button" data-go="rates">' + tr('比较并选择方案','Compare rates') + ' →</button>') +
    '</div><div><h3>' + tr('准备进度','Preparation') + '</h3><ul>' + progressItems +
    '</ul><h3>' + tr('向承运人核验','Confirm with the carrier') + '</h3><ul>' +
    shownPending(pending).map(item => '<li>' + esc(pendingCost(item)) + '</li>').join('') + '</ul></div></div></article>';
}
// The sea checklist: chosen line, recipient and items, then the offline steps up to the US tracking number.
// The checklist for the company's own line (sea to the US, luggage by air back to China).
function renderSeaSummary() {
  const {selected_service:selected, progress, fields:f} = task;
  const home = progress.mode === 'air', sign = home ? '¥' : '$';
  const check = task.checks?.kind === progress.mode ? task.checks : null;
  const pendingDrafts = dirty('rates') || dirty('documents');
  const places = [f.origin_province || tr('待填写', 'To be filled'), (f.destination_city || f.destination_state || tr('美国', 'United States')) + (f.destination_zip ? ' ' + f.destination_zip : '')];
  const route = (home ? places.reverse() : places).join(' → ');
  const size = [f.length_cm, f.width_cm, f.height_cm].every(Boolean) ? [f.length_cm, f.width_cm, f.height_cm].map(kgText).join(' × ') + ' cm' : '';
  const facts = [f.goods, f.weight_kg ? kgText(f.weight_kg) + ' kg' : '', size].filter(Boolean).map(esc).join(' · ');
  const chosen = progress.steps[1].status === 'complete';
  const price = chosen ? shownPrice(selected.known_subtotal, 'CNY', task.quote?.exchange?.usd_cny) : null;
  const line = chosen ? '<p><strong>' + esc(tr(selected.name, selected.name_en || selected.name)) + '</strong> · ' + price.text +
    (price.converted ? ' <small>(' + esc(price.original) + ')</small>' : '') + '<br><small>' + esc(tr(selected.transit_zh, selected.transit_en)) +
    (selected.duties_included ? tr(home ? ' · 包清关包税' : ' · 包税', ' · duties included') : '') +
    (home ? tr(' · 最终按取件称重收费', ' · final charge by measured weight') : tr(' · 最终按仓库称重收费', ' · final charge by warehouse weight')) +
    (task.timeline && !task.payment?.deposit ? '<br>' + esc(etaText(task.timeline.eta_from, task.timeline.eta_to)) + tr('（今天付款）', ' (if paid today)') : '') + '</small></p>'
    : '<button class="text-button" data-go="rates">' + (home ? tr('比较并选回国空运渠道', 'Compare air lines') : tr('比较并选海运或空运渠道', 'Compare sea and air lines')) + ' →</button>';
  const party = (prefix, label) => f[prefix + '_name'] || f[prefix + '_address']
    ? '<p>' + [f[prefix + '_name'], f[prefix + '_phone'], f[prefix + '_email'], f[prefix + '_address']].filter(Boolean).map(esc).join('<br>') + '</p>'
    : '<button class="text-button" data-go="documents">' + label + ' →</button>';
  const recipient = home
    ? '<h3>' + tr('美国取件', 'US pickup') + '</h3>' + party('sender', tr('填写取件地址', 'Add the pickup address')) +
      '<h3>' + tr('国内收件人', 'Recipient in China') + '</h3>' + party('recipient', tr('填写收件人', 'Add the recipient'))
    : '<h3>' + tr('寄件人（中国）', 'Sender (China)') + '</h3>' + party('sender', tr('填写寄件人', 'Add the sender')) +
      '<h3>' + tr('美国收件人', 'US recipient') + '</h3>' + party('recipient', tr('填写收件人', 'Add the recipient'));
  const items = check?.lines?.length ? '<ul>' + check.lines.map(row => '<li>' + esc(row.description) + ' × ' + row.quantity + ' · ' + sign + money(row.unit_price) + '</li>').join('') +
    '</ul><p>' + tr('申报合计 ', 'Declared total ') + sign + money(check.calculated_total) + '</p>' : '<button class="text-button" data-go="documents">' + tr('填写货品清单', 'Add the items') + ' →</button>';
  const missing = [...new Set([...(check?.issues || []).map(issueText), ...progress.steps.slice(0, 3).filter(step => step.status !== 'complete').map(step => stepText(step, home))])];
  const missingList = missing.length ? '<h3>' + tr('还缺什么', 'Still needed') + '</h3><ul>' + missing.map(item => '<li>' + esc(item) + '</li>').join('') + '</ul>' : '';
  const steps = '<ol class="sea-steps">' + (task.company_steps || []).map((step, index) => '<li class="' + (step.done ? 'done' : '') + '"><span aria-hidden="true">' + (step.done ? '✓' : index + 1) +
    '</span><strong>' + esc(tr(step.zh, step.en)) + '</strong><small>' + esc(tr(step.detail_zh, step.detail_en)) + '</small></li>').join('') + '</ol>';
  const draft = pendingDrafts ? '<p class="draft-status">' + tr('清单仅显示已保存内容。请先保存草稿再打印。', 'This checklist shows saved details. Save your drafts before printing.') + '</p>' : '';
  $('summary-output').innerHTML = draft + '<article class="card"><div class="card-head"><h2>' +
    (progress.ready_for_summary && !pendingDrafts ? stageHeading() : tr('仍需补齐信息', 'Details to complete')) + '</h2>' +
    '<button class="button secondary" id="print-summary" data-mutation>' + tr('打印清单', 'Print checklist') + '</button></div>' +
    (task.is_demo ? '<span class="pill amber">' + tr('示例任务', 'Sample shipment') + '</span>' : '') +
    '<div class="summary-grid"><div><h3>' + tr('包裹与路线', 'Parcel and route') + '</h3><p>' + esc(route) + (facts ? '<br>' + facts : '') + '</p>' +
    '<h3>' + (home ? tr('回国空运渠道', 'Air line') : (task.selected_service?.by_air ? tr('空运渠道', 'Air line') : tr('海运渠道', 'Sea line'))) + '</h3>' + line + recipient +
    '<h3>' + tr('货品清单', 'Items') + '</h3>' + items + '</div><div>' + missingList +
    progressCard() + paymentCard(progress, home) + inboundCard(home) +
    '<h3>' + tr('接下来怎么寄', 'What happens next') + '</h3>' + steps +
    '</div></div></article>';
}
// After payment: the parcel's journey, done stages with their dates and the rest with estimated dates.
function progressCard() {
  const line = task.timeline;
  if (!line || !task.payment?.deposit) return '';
  const steps = line.stages.map(stage => '<li class="' + (stage.done ? 'done' : '') + (stage.key === line.current ? ' current' : '') + '">' +
    '<span class="track-dot" aria-hidden="true"></span><strong>' + esc(tr(stage.zh, stage.en)) + '</strong>' +
    '<time>' + esc(stage.done ? dayText(stage.date) : tr('预计 ', 'est. ') + spanText(stage.from, stage.to)) + '</time></li>').join('');
  return '<section class="track-card"><h3>' + tr('物流进度', 'Shipping progress') + '</h3>' +
    '<p class="track-eta">' + esc(etaText(line.eta_from, line.eta_to, line.delivered)) + '</p><ol class="track-steps">' + steps + '</ol>' +
    (line.delivered ? '' : '<p class="pay-note">' + tr('日期为预计，实际以物流更新为准。', 'Dates are estimates; the actual dates appear as the parcel moves.') + '</p>') + '</section>';
}
// The checklist heading says where the shipment stands once everything is filled in.
function stageHeading() {
  const status = task.status;
  if (!status || ['draft', 'choose', 'documents', 'ready'].includes(status.key)) return tr('寄件信息已填写完整', 'All details complete');
  return status.done ? tr(status.next_zh, status.next_en) : tr('下一步：' + status.next_zh, 'Next: ' + status.next_en);
}
// After prepaying by sea: the warehouse address to copy and the domestic courier number, on the checklist itself.
function inboundCard(home) {
  const pay = task.payment;
  if (home || !pay?.deposit || pay.weighed) return '';
  const warehouse = (task.company_steps || []).find(step => step.id === 'warehouse');
  const saved = task.fields.inbound_tracking || '';
  return '<section class="inbound-card"><h3>' + tr('寄到仓库', 'Send it to the warehouse') + '</h3>' +
    '<p class="inbound-address">' + esc(tr(warehouse?.detail_zh || '', warehouse?.detail_en || '')) + '</p>' +
    '<button type="button" class="button secondary compact" data-copy-warehouse>' + tr('复制地址', 'Copy address') + '</button>' +
    '<label class="inbound-label" for="summary-inbound">' + tr('寄出后填国内快递单号', 'Domestic courier number, once sent') + '</label>' +
    '<div class="inbound-row"><input id="summary-inbound" value="' + esc(saved) + '" placeholder="' + tr('例如 SF1234567890', 'e.g. SF1234567890') + '" autocomplete="off">' +
    '<button type="button" class="button primary compact" data-save-inbound data-mutation>' + (saved ? tr('更新', 'Update') : tr('保存', 'Save')) + '</button></div>' +
    (saved ? '<p class="pay-note">' + tr('✓ 已保存，仓库将据此识别你的包裹。', '✓ Saved. The warehouse will match your parcel by this number.') + '</p>' : '') + '</section>';
}
// Simulated payment: prepay the estimate, then the warehouse (or pickup) weighs it and the difference is settled.
// The customer's pick; until they pick, the English page starts on Bank card and the Chinese page on WeChat Pay.
let payMethod = null;
const chosenPayMethod = () => payMethod && (language === 'en' || payMethod !== 'card') ? payMethod : (language === 'en' ? 'card' : 'wechat');
function paymentCard(progress, home) {
  const pay = task.payment, selected = task.selected_service || {};
  if (!pay && !(progress.ready_for_summary && selected.service)) return '';
  // Amounts follow the page's currency like the rates do: "$64.36 (¥432.00)" in USD, "¥432.00" in CNY. The rate is
  // the quote's own (or the one implied by the chosen line's USD figure).
  const rate = task.quote?.exchange?.usd_cny || (selected.approx_usd ? selected.known_subtotal / selected.approx_usd : null);
  const yuan = amount => { const p = shownPrice(amount, 'CNY', rate); return p.converted ? p.text + ' (' + p.original + ')' : p.text; };
  const short = amount => shownPrice(amount, 'CNY', rate).text;
  const where = home ? tr('取件', 'pickup') : tr('仓库', 'warehouse');
  const methodName = row => tr(row.method_zh, row.method_en);
  const when = value => new Date(value).toLocaleString(language === 'en' ? 'en-US' : 'zh-CN', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'});
  const methods = '<div class="pay-methods" role="radiogroup" aria-label="' + tr('付款方式', 'Payment method') + '">' +
    // The English page also offers a bank card (simulated like the others: no card details are asked for).
    [...(language === 'en' ? [['card', '银行卡', 'Bank card']] : []), ['wechat', '微信支付', 'WeChat Pay'], ['alipay', '支付宝', 'Alipay']].map(([key, zh, en]) =>
      '<button type="button" role="radio" aria-checked="' + String(chosenPayMethod() === key) + '" class="pay-method ' + key + '" data-pay-method="' + key + '">' + tr(zh, en) + '</button>').join('') + '</div>';
  const payButton = (kind, amount) => methods + '<button type="button" class="button primary pay-button" data-pay="' + kind + '" data-mutation>' +
    tr('模拟支付 ', 'Pay (simulated) ') + short(amount) + '</button><p class="pay-fineprint">' + tr('模拟付款，不会实际扣款。', 'Simulated payment: no money is charged.') + '</p>';
  let body;
  if (!pay) {
    body = '<p class="pay-amount">' + tr('预付 ', 'Prepay ') + '<strong>' + yuan(selected.known_subtotal) + '</strong></p>' +
      '<p class="pay-note">' + tr('按估算运费预付，' + where + '称重后多退少补。', 'Pay the estimate now; the difference is settled after the ' + where + ' weighs it.') + '</p>' + payButton('deposit', selected.known_subtotal);
  } else {
    const d = pay.deposit, w = pay.weighed;
    body = '<p class="pay-line done">✓ ' + tr('已预付 ', 'Prepaid ') + yuan(d.amount) + ' · ' + methodName(d) + ' · ' + when(d.paid_at) + '</p>';
    if (!w) {
      body += '<p class="pay-note">' + (home ? tr('取件称重后，这里将显示需补交或退回的金额。', 'After the pickup weighs it, the difference shows here.')
        : tr('包裹到仓库称重后，这里将显示需补交或退回的金额。', 'Once the warehouse weighs it, the difference shows here.')) +
        ' <button type="button" class="text-button" data-pay-refresh>' + tr('刷新', 'Refresh') + '</button></p>';
    } else {
      body += '<p class="pay-line">' + tr(where + '称重：' + kgText(w.weight_kg) + ' kg，计费 ' + kgText(w.charged_kg) + ' kg，实际运费 ',
        'Weighed: ' + kgText(w.weight_kg) + ' kg, charged ' + kgText(w.charged_kg) + ' kg, final charge ') + '<strong>' + yuan(w.total) + '</strong></p>';
      if (pay.status === 'balance_due') body += '<p class="pay-amount">' + tr('还需补 ', 'Still to pay ') + '<strong>' + yuan(pay.difference) + '</strong></p>' + payButton('balance', pay.difference);
      else {
        if (pay.balance) body += '<p class="pay-line done">✓ ' + tr('已补差价 ', 'Difference paid ') + yuan(pay.balance.amount) + ' · ' + methodName(pay.balance) + '</p>';
        if (pay.refund) body += '<p class="pay-line done">✓ ' + tr('多付的 ' + yuan(pay.refund.amount) + ' 已退回' + methodName(pay.refund), yuan(pay.refund.amount) + ' refunded to ' + methodName(pay.refund)) + '</p>';
        if (!pay.balance && !pay.refund) body += '<p class="pay-note">' + tr('实测运费与预付金额一致，无需补交或退款。', 'The weight matched the estimate: nothing to pay or refund.') + '</p>';
        body += '<p class="pay-settled">' + tr('运费已结清', 'Paid in full') + '</p>';
      }
    }
  }
  return '<section class="pay-card"><h3>' + tr('付款', 'Payment') + '</h3>' + body + '</section>';
}
// While a paid shipment is on its way, the checklist picks up the staff console's updates by itself.
setInterval(async () => {
  if (currentView !== 'summary' || busy || document.hidden || !task?.payment?.deposit || task.timeline?.delivered) return;
  try {
    const fresh = await api('/api/task?id=' + encodeURIComponent(task.id));
    if (fresh.id === task.id && JSON.stringify([fresh.payment, fresh.shipping]) !== JSON.stringify([task.payment, task.shipping])) { task = fresh; render(); updateCurrentHistory(); }
  } catch {}
}, 8000);
$('summary-output').addEventListener('click', event => {
  const method = event.target.closest('[data-pay-method]');
  if (method) { payMethod = method.dataset.payMethod; render(); return; }
  const button = event.target.closest('[data-pay]');
  if (button) { run(tr('正在付款…', 'Paying…'), async () => { await action('/api/pay', {kind:button.dataset.pay, method:chosenPayMethod()}); toast(tr('付款成功（模拟）', 'Paid (simulated)')); }); return; }
  if (event.target.closest('[data-copy-warehouse]')) {
    const text = event.target.closest('.inbound-card').querySelector('.inbound-address').textContent;
    const copied = navigator.clipboard?.writeText(text);
    (copied || Promise.reject()).then(() => toast(tr('地址已复制', 'Address copied')), () => toast(tr('复制失败，请手动选中地址复制', 'Could not copy; select the address by hand'), true));
    return;
  }
  if (event.target.closest('[data-save-inbound]')) {
    const value = $('summary-inbound').value.trim();
    if (!value) { toast(tr('先填上国内快递单号', 'Enter the courier number first'), true); $('summary-inbound').focus(); return; }
    run(tr('正在保存…', 'Saving…'), async () => {
      await action('/api/documents/check', {fields:{inbound_tracking:value}});
      forms.documents.elements.inbound_tracking.value = task.fields.inbound_tracking || value;
      toast(tr('快递单号已保存', 'Courier number saved'));
    });
    return;
  }
  if (event.target.closest('[data-pay-refresh]')) run(tr('正在刷新…', 'Refreshing…'), async () => { task = await api('/api/task?id=' + encodeURIComponent(task.id)); render(); });
});
function render() {
  if (!task) return;
  const docMode = companyMode() || 'fedex';
  $('view-documents').classList.toggle('sea', docMode === 'sea');
  // Where to send the parcel in China (a simulated address), shown above the courier-number field.
  const warehouse = (task.company_steps || []).find(step => step.id === 'warehouse');
  // The warehouse address and courier number appear only once the recipient and items are filled in and checked
  // (or a courier number is already saved): that is when the parcel is ready to be sent.
  const hasInbound = Boolean(forms.documents.elements.inbound_tracking.value.trim() || task.fields?.inbound_tracking);
  document.querySelector('.inbound-box').classList.toggle('not-yet', !(task.progress?.ready_for_summary || hasInbound));
  if (hasInbound) { $('inbound-field').hidden = false; $('inbound-toggle').hidden = true; }
  else if ($('inbound-toggle').getAttribute('aria-expanded') !== 'true') { $('inbound-field').hidden = true; $('inbound-toggle').hidden = false; }
  $('warehouse-address').innerHTML = warehouse ? '<strong>' + tr('仓库地址', 'Warehouse address') + '</strong>' + esc(tr(warehouse.detail_zh, warehouse.detail_en)) : '';
  for (const element of all('#view-documents [data-modes]')) element.hidden = !element.dataset.modes.split(' ').includes(docMode);
  storageSet('parcel-task-id', task.id);

  $('task-short').hidden = !task.is_demo;
  $('task-short').textContent = tr('示例任务', 'Sample shipment');
  const f = task.fields;

  for (const kind of Object.keys(forms)) {
    const latest = savedValues(kind);
    let values = latest;
    if (drafts[kind]) {
      const rebased = D.rebaseDraft(drafts[kind].base, drafts[kind].values, latest);
      values = rebased.values;
      if (Object.keys(D.changedFields(rebased.base, rebased.values)).length) {
        drafts[kind] = {base:rebased.base, values:rebased.values};
        if (!D.saveDraft(draftStorage(), draftKey(kind), drafts[kind])) storageAvailable = false;
      } else { delete drafts[kind]; storageRemove(draftKey(kind)); }
    }
    fill(forms[kind], values);
    if (kind === 'rates') syncRateExtras();
    if (kind === 'documents') { $('item-rows').replaceChildren(); (values.items?.length ? values.items : [{}]).forEach(itemRow); }
  }

  const chosenLine = task.selected_service?.known_subtotal != null
    ? tr(task.selected_service.name, task.selected_service.name_en || task.selected_service.name) + tr(' · 预估 ', ' · estimate ') + shownPrice(task.selected_service.known_subtotal, 'CNY', task.quote?.exchange?.usd_cny).text : '';
  $('document-shipment').textContent = [f.goods, f.weight_kg ? kgText(f.weight_kg) + ' kg' : '', chosenLine].filter(Boolean).join(' · ');
  renderMessages(); renderDraftStatus(); renderQuote(); renderChecks(); renderTracking(); renderProgress(); renderSummary();
  renderAssistantShipment(); renderHandoff();
  if (busy) lockNewControls();
}
function activityDate(value, options = {month:'short', day:'numeric'}) {
  if (!value || Number.isNaN(new Date(value).valueOf())) return '';
  return new Date(value).toLocaleString(tr('zh-CN', 'en-US'), options);
}
function formatDeliveryDate(value) {
  if (!value) return '';
  const options = /^\d{4}-\d{2}-\d{2}$/.test(value) ? {dateStyle:'medium', timeZone:'UTC'} : {dateStyle:'medium'};
  return activityDate(value, options) || value;
}
function taskLabel(row) {
  const sides = [placeText(row.origin), placeText(row.city) || row.destination_zip].filter(Boolean);
  const route = (row.direction === 'us_cn' ? sides.reverse() : sides).join(' → ');
  return [row.is_demo ? tr('示例任务', 'Sample shipment') : '', row.goods, route,
    row.weight_kg ? kgText(row.weight_kg) + ' kg' : ''].filter(Boolean).join(' · ') ||
    tr('未命名寄件', 'Untitled shipment');
}
// Shipments started under the old FedEx flow (FedEx is now a reference price only) stay out of every list.
const listed = row => !['IE', 'IP', 'IPE'].includes(row.selected_service);
function renderHistory() {
  $('task-history').innerHTML = historyRows.filter(row => row.id === task.id || (listed(row) && (row.origin || row.goods || row.selected_service || row.is_demo))).map(row => '<option value="' + esc(row.id) + '">' + esc(taskLabel(row)) + '</option>').join('');
  $('task-history').value = task.id;
  const entries = historyRows.filter(row => !row.is_demo && listed(row)).flatMap(row => {
    const entries = [];
    if (row.origin || row.goods || row.selected_service) entries.push({title:taskLabel(row), date:row.updated_at, id:row.id, view:row.status?.view || 'rates', status:row.status});
    if (row.tracking?.number) entries.push({title:trackingStatus(row.tracking.status) + ' · ' + row.tracking.number, date:row.tracking.queried_at, id:row.id, view:'tracking'});
    return entries;
  }).sort((a, b) => (Date.parse(b.date) || 0) - (Date.parse(a.date) || 0)).slice(0, 3);
  $('recent-activity').innerHTML = entries.length ? entries.map(entry =>
    '<button class="activity-entry" type="button" data-history-id="' + esc(entry.id) + '" data-history-view="' + entry.view + '" data-mutation>' +
    '<span><strong>' + esc(entry.title) + '</strong><time>' + esc(activityDate(entry.date)) +
    '</time></span>' + (entry.status ? statusPill(entry.status) : '') + '<span aria-hidden="true">→</span></button>').join('') :
    '<p class="activity-empty">' + tr('还没有寄件或追踪记录。', 'No shipments or tracking activity yet.') + '</p>';
  renderContinueCard();
  renderMyShipments();
  renderHeaderShop();
  if (busy) lockNewControls();
}
// Delivery estimates: "预计 12月30日–1月11日 送达" / "Est. delivery Dec 30 – Jan 11".
function dayText(iso) {
  const day = new Date(iso + 'T00:00:00');
  return language === 'en' ? day.toLocaleDateString('en-US', {month:'short', day:'numeric'}) : (day.getMonth() + 1) + '月' + day.getDate() + '日';
}
function spanText(from, to) {
  if (from === to) return dayText(from);
  // Within one month the month is written once: 12月4日–6日, Dec 4 – 6.
  const sameMonth = from.slice(0, 7) === to.slice(0, 7), last = new Date(to + 'T00:00:00').getDate();
  return dayText(from) + tr('–', ' – ') + (sameMonth ? tr(last + '日', String(last)) : dayText(to));
}
function etaText(from, to, delivered) {
  if (!from) return '';
  return delivered ? tr(dayText(to) + ' 已签收', 'Delivered ' + dayText(to)) : tr('预计 ' + spanText(from, to) + ' 送达', 'Est. delivery ' + spanText(from, to));
}
// Each shipment's stage as a small coloured label.
function statusPill(status) {
  return '<span class="status-pill status-' + esc(status.key) + '">' + esc(tr(status.zh, status.en)) + '</span>';
}
// Home: a slim bar under the header for the latest unfinished shipment. Closing it hides it until
// that shipment moves to another stage.
function renderContinueCard() {
  const row = historyRows.find(row => !row.is_demo && listed(row) && (row.origin || row.goods) && row.status && !row.status.done);
  const key = row ? row.id + ':' + row.status.key : '';
  const show = Boolean(row) && storageGet('parcel-continue-dismissed') !== key;
  $('continue-card').hidden = !show;
  if (!show) return;
  $('continue-card').innerHTML = '<div class="container continue-inner">' +
    '<span class="continue-kicker">' + tr('继续上次的寄件', 'Pick up where you left off') + '</span>' +
    '<strong class="continue-label">' + esc(taskLabel(row)) + '</strong>' + statusPill(row.status) +
    '<span class="continue-next">' + esc(tr('下一步：' + row.status.next_zh, 'Next: ' + row.status.next_en)) + '</span>' +
    '<button type="button" class="continue-go" data-history-id="' + esc(row.id) + '" data-history-view="' + esc(row.status.view) + '" data-mutation>' + tr('继续', 'Continue') + ' →</button>' +
    '<button type="button" class="continue-close" data-continue-dismiss="' + esc(key) + '" aria-label="' + tr('关闭', 'Dismiss') + '">×</button></div>';
}
// The chosen line and its amount, as the order list gives it: final charge, else prepaid, else the estimate.
function lineOf(t) {
  const selected = t.selected_service;
  if (!selected?.service) return null;
  const pay = t.payment || {}, weighed = pay.weighed || {}, deposit = pay.deposit || {};
  const amount = weighed.total ?? deposit.amount ?? selected.known_subtotal;
  return {service:selected.service, kind:selected.kind, name:selected.name, name_en:selected.name_en, amount,
    amount_kind:weighed.total != null ? 'final' : deposit.amount != null ? 'prepaid' : 'estimate', paid:Boolean(pay.deposit)};
}

// Header: the cart (a line chosen, not paid yet) and the order list, like a shop's.
let headerPanel = null, orderTab = 'all';
const ORDER_TABS = [['all', '全部', 'All'], ['pay', '待付款', 'To pay'], ['send', '待寄出', 'To ship'], ['transit', '运输中', 'In transit'], ['delivered', '已签收', 'Delivered']];
function orderRows() { return historyRows.filter(row => !row.is_demo && listed(row) && (row.origin || row.goods) && row.status); }
function cartRows() { return orderRows().filter(row => row.line && !row.line.paid); }
function orderGroup(row) {
  const key = row.status.key;
  if (!row.line) return 'draft';
  if (!row.line.paid || key === 'balance_due') return 'pay';
  if (key === 'in_transit' || key === 'out_for_delivery') return 'transit';
  if (key === 'delivered') return 'delivered';
  return 'send';
}
function lineText(line) {
  if (!line) return '';
  const label = {final:tr('实付', 'Final'), prepaid:tr('已预付', 'Prepaid'), estimate:tr('预估', 'Estimate')}[line.amount_kind];
  return esc(tr(line.name || line.service, line.name_en || line.name || line.service)) +
    (line.amount != null ? ' · <span class="panel-amount">¥' + money(line.amount) + '</span> <span>' + label + '</span>' : '');
}
function renderHeaderShop() {
  const count = cartRows().length;
  $('cart-count').hidden = !count;
  $('cart-count').textContent = count > 99 ? '99+' : String(count);
  $('open-cart').setAttribute('aria-label', tr('购物车', 'Cart') + (count ? tr('，' + count + ' 单待付款', ', ' + count + ' to pay') : ''));
  if (headerPanel) renderHeaderPanel();
}
function renderHeaderPanel() {
  const panel = $('header-panel');
  if (headerPanel === 'cart') {
    const rows = cartRows();
    panel.innerHTML = '<h2 id="header-panel-title">' + tr('购物车', 'Cart') + (rows.length ? tr('（' + rows.length + '）', ' (' + rows.length + ')') : '') + '</h2>' +
      '<p class="panel-sub">' + tr('已选好渠道、还没付款的寄件。', 'Shipments with a line chosen, not paid yet.') + '</p>' +
      (rows.length ? '<ul class="panel-list">' + rows.map(row =>
        '<li class="panel-item"><strong>' + esc(taskLabel(row)) + '</strong>' +
        '<div class="panel-meta">' + lineText(row.line) + '</div>' +
        '<div class="panel-meta">' + statusPill(row.status) + esc(tr('下一步：' + row.status.next_zh, 'Next: ' + row.status.next_en)) + '</div>' +
        '<div class="panel-actions"><button type="button" class="text-button" data-unselect="' + esc(row.id) + '" data-mutation>' + tr('移出购物车', 'Remove') + '</button>' +
        '<button type="button" class="button primary" data-history-id="' + esc(row.id) + '" data-history-view="' + esc(row.status.view) + '" data-mutation>' +
        (row.status.key === 'pay' ? tr('去付款', 'Pay') : tr('去填写', 'Continue')) + ' →</button></div></li>').join('') + '</ul>' +
        '<p class="panel-foot">' + tr('预估运费按网页报价，仓库称重后多退少补。移出购物车只是取消选好的渠道，寄件还在“订单”里。', 'Estimates follow the site’s quote; the difference is settled after weighing. Removing only cancels the chosen line; the shipment stays in Orders.') + '</p>'
        : '<div class="panel-empty">' + tr('购物车是空的。比较运费、选好渠道后，没付款的寄件会放在这里。', 'Your cart is empty. Once you choose a line, unpaid shipments wait here.') +
          '<br><button type="button" class="button secondary" data-panel-go="rates">' + tr('去寄件', 'Ship a parcel') + ' →</button></div>');
  } else {
    const rows = orderRows(), counts = {};
    for (const row of rows) counts[orderGroup(row)] = (counts[orderGroup(row)] || 0) + 1;
    const shown = rows.filter(row => orderTab === 'all' || orderGroup(row) === orderTab);
    panel.innerHTML = '<h2 id="header-panel-title">' + tr('我的订单', 'My orders') + '</h2>' +
      '<div class="panel-tabs" role="tablist">' + ORDER_TABS.map(([key, zh, en]) => {
        const n = key === 'all' ? rows.length : counts[key] || 0;
        return '<button type="button" role="tab" data-order-tab="' + key + '" aria-selected="' + (orderTab === key) + '">' + tr(zh, en) + (n ? '<span class="count">' + n + '</span>' : '') + '</button>';
      }).join('') + '</div>' +
      (shown.length ? '<ul class="panel-list">' + shown.map(row =>
        '<li><button type="button" class="panel-item panel-order" data-history-id="' + esc(row.id) + '" data-history-view="' + esc(row.status.view) + '" data-mutation>' +
        '<span class="panel-top"><strong>' + esc(taskLabel(row)) + '</strong>' + statusPill(row.status) + '</span>' +
        '<span class="panel-meta">' + esc(orderDate(row.updated_at)) + (row.line ? ' · ' + lineText(row.line) : '') + '</span>' +
        (row.status.eta_from ? '<span class="panel-meta">' + esc(etaText(row.status.eta_from, row.status.eta_to, row.status.delivered)) + '</span>'
          : '<span class="panel-meta">' + esc(row.status.done ? tr(row.status.next_zh, row.status.next_en) : tr('下一步：' + row.status.next_zh, 'Next: ' + row.status.next_en)) + '</span>') +
        '</button></li>').join('') + '</ul>'
        : '<div class="panel-empty">' + (orderTab === 'all' ? tr('还没有寄件记录。', 'No shipments yet.') : tr('这一栏暂时没有订单。', 'Nothing here yet.')) + '</div>');
  }
}
function orderDate(value) {
  return value ? new Date(value).toLocaleDateString(tr('zh-CN', 'en-US'), {month:'numeric', day:'numeric'}) : '';
}
function openHeaderPanel(kind) {
  headerPanel = headerPanel === kind ? null : kind;
  for (const button of all('[data-header-panel]')) button.setAttribute('aria-expanded', String(button.dataset.headerPanel === headerPanel));
  $('header-panel').hidden = !headerPanel;
  // On a phone the panel spans the screen just under the icons, wherever the header has wrapped them.
  $('header-panel').style.setProperty('--panel-top', Math.round($('open-cart').getBoundingClientRect().bottom + 8) + 'px');
  if (headerPanel) { renderHeaderPanel(); refreshHistory().catch(() => {}); }
}
function closeHeaderPanel() { if (headerPanel) openHeaderPanel(headerPanel); }

// Tracking page: the customer's own shipments with Parcel Desk and where each one stands.
function renderMyShipments() {
  const rows = historyRows.filter(row => !row.is_demo && listed(row) && (row.origin || row.goods) && row.status).slice(0, 6);
  $('my-shipments').hidden = !rows.length;
  if (!rows.length) return;
  $('my-shipments').innerHTML = '<h2 id="my-shipments-title">' + tr('我的寄件', 'My shipments') + '</h2><ul class="my-shipment-list">' + rows.map(row =>
    '<li><div class="my-shipment-text"><strong>' + esc(taskLabel(row)) + '</strong><span>' + statusPill(row.status) +
    esc(row.status.done ? tr(row.status.next_zh, row.status.next_en) : tr('下一步：' + row.status.next_zh, 'Next: ' + row.status.next_en)) +
    (row.status.eta_from ? ' · ' + esc(etaText(row.status.eta_from, row.status.eta_to, row.status.delivered)) : '') + '</span></div>' +
    '<button type="button" class="button secondary compact" data-history-id="' + esc(row.id) + '" data-history-view="' + esc(row.status.view) + '" data-mutation>' +
    (row.status.view === 'summary' ? tr('查看', 'View') : tr('继续', 'Continue')) + ' →</button></li>').join('') + '</ul>' +
    '<p class="my-shipments-note">' + tr('包裹发出后会给你尾程快递单号，在上面输入就能查物流。', 'Once your parcel ships you get a tracking number to enter above.') + '</p>';
}
async function refreshHistory() {
  historyRows = (await api('/api/tasks')).tasks;
  renderHistory();
}
function updateCurrentHistory() {
  const f = task.fields, tracking = task.tracking;
  const row = {id:task.id, origin:f.origin_province, city:f.destination_city, destination_zip:f.destination_zip, direction:f.direction,
    goods:f.goods, weight_kg:f.weight_kg, updated_at:task.updated_at, is_demo:task.is_demo,
    selected_service:task.selected_service?.service, status:task.status, line:lineOf(task),
    tracking:tracking?.data_type === 'live_api' ? {number:tracking.tracking_number, status:tracking.status, queried_at:tracking.queried_at} : null};
  historyRows = [row, ...historyRows.filter(old => old.id !== task.id)];
  renderHistory();
}
async function switchTo(next) {
  if (task) storageSet('parcel-chat-draft:' + task.id, $('chat-message').value);
  task = next; restoreDrafts(); lastMessageKey = '';
  sampleTracking = null;
  $('chat-message').value = storageGet('parcel-chat-draft:' + task.id) || '';
  $('tracking-number').value = task.tracking?.data_type === 'live_api' ? task.tracking.tracking_number : '';
  $('rate-options').open = false;
  for (const kind of ['rates','documents','tracking']) formError(kind, '');
  render(); await refreshHistory();
}
function renderCards(documents) {
  $('search-output').innerHTML = documents.length ? documents.map(d => '<article class="card knowledge-card"><span class="retrieval-id">' + esc(d.id) + ' · ' + esc({dense:tr('向量', 'dense'), hybrid:'BM25+TF-IDF', bm25:'BM25', tfidf:'TF-IDF', keyword:tr('关键词', 'keyword')}[d.retrieval_method] || d.retrieval_method) + ' ' + esc(d.score) + '</span><h3>' + esc(d.title) + '</h3><p>' + esc(d.text) + '</p><div class="source-footer"><span>资料日期 ' + esc(d.source_date || d.date || '见来源') + (d.page ? ' · 第 ' + esc(d.page) + ' 页' : '') + '</span><a target="_blank" rel="noopener" href="' + esc(d.source_url) + '">查看来源 ↗</a></div></article>').join('') : '<article class="card"><h3>没有找到匹配依据</h3><p>请换一个具体问题，例如体积重、货品描述或住宅派送。</p></article>';
}
async function loadHelp() {
  const [help, sources] = await Promise.all([api('/api/help'), api('/api/sources')]);
  helpData = help; helpSources = Object.fromEntries(sources.documents.map(doc => [doc.id, doc]));
  knowledgeLoaded = true; renderHelp();
}
const helpText = (item, key) => item[key + '_' + language] ?? item[key + '_zh'];
function sourceName(doc) {
  const url = doc.source_url || doc.url || '';
  const names = [['rates-exp', '2026 中国出口费率表', '2026 China export rate table'], ['rates-zi', '2026 分区表', '2026 zone chart'],
    ['rates-sur', '2026 附加费表', '2026 surcharge table'], ['surcharges.html', '附加费页面', 'surcharges page'],
    ['commercial-invoice', '商业发票填写指南', 'commercial invoice guide'], ['customs-documents', '报关文件指南', 'customs documents guide']];
  const match = names.find(([key]) => url.includes(key));
  if (url.includes('ship24')) return 'Ship24 ' + tr('文档', 'documentation');
  return 'FedEx ' + (match ? tr(match[1], match[2]) : tr('资料', 'reference'));
}
function sourceLine(item) {
  const links = (item.sources || []).map(id => helpSources[id]).filter(Boolean).map(doc =>
    '<a target="_blank" rel="noopener" href="' + esc(doc.source_url || doc.url) + '">' + esc(sourceName(doc)) +
    (doc.page ? tr(' 第 ' + doc.page + ' 页', ', p. ' + doc.page) : '') + '</a>');
  for (const link of item.links || []) links.push('<a target="_blank" rel="noopener" href="' + esc(link.url) + '">' + esc(helpText(link, 'title')) + '</a>');
  if (!links.length) return '';
  return '<span>' + tr('来源：', 'Sources: ') + [...new Set(links)].join(tr('；', '; ')) +
    '</span>';
}
function faqHtml(item, open = false) {
  const details = helpText(item, 'details');
  const example = helpText(item, 'example');
  return '<details class="faq" id="faq-' + esc(item.id) + '"' + (open ? ' open' : '') + '><summary>' + esc(helpText(item, 'q')) + '</summary><div class="faq-body">' +
    '<p>' + esc(helpText(item, 'a')) + '</p>' +
    (example ? '<p class="faq-example"><strong>' + tr('例子', 'Example') + '</strong>' + esc(example) + '</p>' : '') +
    (details?.length ? '<ul class="faq-details">' + details.map(line => '<li>' + esc(line) + '</li>').join('') + '</ul>' : '') +
    (item.calculator ? '<p><button type="button" class="text-button" data-help-calculator>' + tr('用计算器算一下 ↓', 'Try the calculator ↓') + '</button></p>' : '') +
    '<div class="faq-foot">' +
    '<button type="button" class="text-button" data-ask="' + esc(helpText(item, 'q')) + '">' + tr('问在线客服 →', 'Ask customer service →') + '</button></div></div></details>';
}
function renderHelp() {
  if (!helpData) return;
  $('help-topics').innerHTML = helpData.groups.map(group =>
    '<a class="topic-chip" href="#help-' + esc(group.id) + '">' + esc(helpText(group, 'title')) + '</a>').join('');
  $('help-groups').innerHTML = helpData.groups.map(group => {
    const expanded = expandedHelpGroups.has(group.id), hidden = group.items.length - HELP_PREVIEW;
    const shown = expanded ? group.items : group.items.slice(0, HELP_PREVIEW);
    return '<section class="card help-group" id="help-' + esc(group.id) + '"><h2>' + esc(helpText(group, 'title')) + '</h2>' +
      shown.map(item => faqHtml(item)).join('') +
      (hidden > 0 ? '<button type="button" class="text-button help-more" data-help-group="' + esc(group.id) + '" aria-expanded="' + expanded + '">' +
        (expanded ? tr('收起', 'Show fewer') : tr('显示全部 ' + group.items.length + ' 个问题', 'Show all ' + group.items.length + ' questions')) + '</button>' : '') +
      '</section>';
  }).join('');
  renderHelpMatches(); renderWeightResult();
}
function renderHelpMatches() {
  if (!helpMatches) { $('help-results').replaceChildren(); return; }
  const {query, items} = helpMatches;
  $('help-results').innerHTML = '<article class="card help-group help-matches"><div class="card-head"><h2>' +
    (items.length ? tr('和你的问题最相关', 'Closest answers') : tr('没有找到现成的答案', 'No ready answer found')) +
    '</h2><button type="button" class="text-button" id="clear-help-search">' + tr('清除搜索', 'Clear search') + '</button></div>' +
    (items.length ? items.map((item, i) => faqHtml(item, i === 0)).join('') :
      '<p>' + tr('可以换个说法再搜，或者直接问在线客服。', 'Try other words, or ask customer service.') + '</p><button type="button" class="button secondary" data-ask="' + esc(query) + '">' + tr('问在线客服', 'Ask customer service') + '</button>') + '</article>';
}
function helpTokens(text) {
  const lower = text.toLowerCase(), tokens = lower.match(/[a-z0-9]{3,}/g) || [];
  for (const run of lower.match(/[\u4e00-\u9fff]+/g) || []) {
    if (run.length === 1) tokens.push(run);
    for (let i = 0; i < run.length - 1; i++) tokens.push(run.slice(i, i + 2));
  }
  return [...new Set(tokens)];
}
function scoreHelpItem(item, tokens) {
  const question = (item.q_zh + ' ' + item.q_en).toLowerCase();
  const body = [item.a_zh, item.a_en, item.keywords_zh, item.keywords_en, item.example_zh, item.example_en].join(' ').toLowerCase();
  let hits = 0, score = 0;
  for (const token of tokens) {
    // Latin words match at a word start ("batter" finds "batteries"); Chinese uses character pairs.
    const pattern = /^[a-z0-9]+$/.test(token) ? new RegExp('\\b' + token) : null;
    const found = text => pattern ? pattern.test(text) : text.includes(token);
    const inQuestion = found(question), inBody = found(body);
    if (inQuestion || inBody) hits++;
    score += (inQuestion ? 3 : 0) + (inBody ? 1 : 0);
  }
  return {score, coverage: tokens.length ? hits / tokens.length : 0};
}
async function searchHelp(query) {
  if (!helpData) await loadHelp();
  const items = helpData.groups.flatMap(group => group.items);
  const tokens = helpTokens(query);
  // Local matching covers the plain-language answers, including site and customs topics.
  const local = items.map(item => ({item, ...scoreHelpItem(item, tokens)}))
    .filter(row => row.coverage >= 0.5).sort((a, b) => b.score - a.score).map(row => row.item);
  // Retrieval over the source passages (dense when available, else hybrid) adds answers phrased differently from the query.
  const results = (await api('/api/search', {query, method:'auto'})).results;
  const ranked = results.flatMap(doc => items.filter(item => item.sources.includes(doc.id)));
  helpMatches = {query, items:[...new Set([...local.slice(0, 4), ...ranked])].slice(0, 5)};
  renderHelpMatches();
  revealResult('help-results');
}
const sizeLimits = {
  longest_side:['最长边超过 121 cm', 'longest side over 121 cm'], second_side:['第二长边超过 76 cm', 'second-longest side over 76 cm'],
  length_girth:['长度 + 围长超过 266 cm', 'length plus girth over 266 cm'], volume:['体积超过 169,901 cm³', 'volume over 169,901 cm³']
};
function renderWeightResult() {
  const r = weightResult;
  if (!r) { $('weight-result').replaceChildren(); return; }
  if (r.error) { $('weight-result').innerHTML = '<p class="form-error">' + esc(r.error) + '</p>'; return; }
  const dims = r.dims.map(n => Number(n).toLocaleString()).join(' × ');
  const warnings = [];
  if (r.nonstandard) warnings.push(tr('超出标准包裹尺寸（', 'Over standard parcel size (') + r.nonstandard_reasons.map(code => tr(...sizeLimits[code])).join(tr('、', ', ')) +
    tr('），会有额外操作费和最低计费重量，需要人工确认价格。', '): extra handling charges and a minimum charged weight apply, so the price needs review.'));
  if (!r.within_rate_table) warnings.push(tr('收费重量超过 20.5 kg，超出本工具的参考价表范围。', 'The charged weight is above 20.5 kg, beyond this tool\'s rate table.'));
  // The company's two lines first; FedEx is the reference.
  const c = r.company, s = c.sea, a = c.air;
  const row = (label, charged, how) => '<div><dt>' + label + '</dt><dd><strong>' + charged + '</strong><small>' + how + '</small></dd></div>';
  $('weight-result').innerHTML = '<dl class="weight-steps weight-lines">' +
    row(tr('海运寄美国', 'Sea to the US'), kgText(s.charged_kg) + ' kg',
      tr('体积重 ', 'volume ') + dims + ' ÷ ' + s.divisor + ' = ' + kgText(s.volume_kg) + ' kg' + tr('，向上进到 0.5 kg', ', rounded up to 0.5 kg') +
      (s.charged_kg > s.billable_kg ? tr('；不足 12 kg 按 12 kg 收', '; under 12 kg is charged as 12 kg') : '')) +
    row(tr('回国行李空运', 'Luggage home by air'), tr(a.jin + ' 斤', kgText(a.jin * 1.10231) + ' lb'),
      tr('体积重 ', 'volume ') + dims + ' ÷ ' + a.divisor + ' = ' + kgText(a.volume_kg) + ' kg' + tr('，按斤（0.5 kg）向上取整', ', rounded up to 0.5 kg (1.1 lb)')) +
    row(tr('FedEx 参考价', 'FedEx reference'), r.billable_kg + ' kg', tr('体积重 ', 'volume ') + dims + ' ÷ 5000 = ' + r.volumetric_kg + ' kg' + tr('，向上进到 0.5 kg', ', rounded up to 0.5 kg')) +
    '</dl><p>' + tr('实际重量 ', 'Actual weight ') + r.actual_kg + ' kg。' + tr('每条线路都取实际重量和体积重中较大的那个。', ' Each line uses the higher of the actual and volume weight.') + '</p>' +
    warnings.map(text => '<p class="help-warning">' + tr('FedEx 参考价：', 'FedEx reference: ') + esc(text) + '</p>').join('') +
    '<button type="button" class="text-button" data-go="rates">' + tr('用这个包裹估算运费 →', 'Estimate shipping for this parcel →') + '</button>';
}
async function calculateWeight() {
  const ids = ['calc-weight', 'calc-length', 'calc-width', 'calc-height'];
  if (!ids.every(id => $(id).checkValidity() && $(id).value !== '')) return;
  const [weight, length, width, height] = ids.map(id => Number($(id).value));
  try {
    weightResult = {...await api('/api/weight', {weight_kg:weight, length_cm:length, width_cm:width, height_cm:height}), dims:[length, width, height]};
  } catch (error) { weightResult = {error:error.message}; }
  renderWeightResult();
}
$('weight-form').onsubmit = event => { event.preventDefault(); calculateWeight(); };
$('weight-form').oninput = () => { clearTimeout(calculateWeight.timer); calculateWeight.timer = setTimeout(calculateWeight, 350); };
$('help-search-form').onsubmit = event => {
  event.preventDefault();
  const query = $('help-query').value.trim();
  if (query) run(tr('正在查找…', 'Searching…'), () => searchHelp(query));
};
$('view-knowledge').addEventListener('click', event => {
  const ask = event.target.closest('[data-ask]');
  if (ask) {
    openAssistant(ask);
    $('chat-message').value = ask.dataset.ask;
    $('chat-message').focus();
    return;
  }
  if (event.target.closest('[data-help-calculator]')) { $('weight-calculator').scrollIntoView({behavior:'smooth', block:'start'}); $('calc-weight').focus({preventScroll:true}); return; }
  if (event.target.closest('#clear-help-search')) { helpMatches = null; $('help-query').value = ''; renderHelpMatches(); return; }
  const more = event.target.closest('[data-help-group]');
  if (more) {
    const id = more.dataset.helpGroup;
    if (expandedHelpGroups.has(id)) expandedHelpGroups.delete(id); else expandedHelpGroups.add(id);
    renderHelp();
    const button = document.querySelector('[data-help-group="' + id + '"]');
    if (button) button.focus({preventScroll:true});
    if (!expandedHelpGroups.has(id)) $('help-' + id)?.scrollIntoView({block:'nearest'});
    return;
  }
  const chip = event.target.closest('.topic-chip');
  if (chip) { event.preventDefault(); $(chip.getAttribute('href').slice(1))?.scrollIntoView({behavior:'smooth', block:'start'}); }
});
async function loadEvaluation() {
  const e = await api('/api/evaluation'); evaluationLoaded = true;
  if (e.status === 'not_run') { $('evaluation-output').innerHTML = '<article class="card"><h2>测试尚未运行</h2></article>'; return; }
  const labels = {ConversationCorrectnessTests:'对话正确性',PreparationFlowTests:'准备流程',PreparationHTTPTests:'准备流程接口',RateTests:'费用与范围',DocumentTests:'单证与CSV',WorkflowTests:'任务与对话',HTTPTests:'网页接口',ModelContractTests:'模型接口协议',ChatCorrectnessTests:'对话正确性',TaskFlowTests:'任务流程',ModelConversationTests:'模型对话',ConversationExperienceTests:'对话体验',ModelSettingsTests:'模型设置',ModelSettingsHTTPTests:'模型设置接口',EnglishStatementTests:'英文需求识别',ForcedToolTests:'模型工具调用',HelpContentTests:'帮助内容',BillableWeightTests:'收费重量',HelpHTTPTests:'帮助页接口',StaleDestinationTests:'目的地冲突',ChatRateErrorTests:'对话费用错误',CsvImportTests:'CSV 导入',DocumentTotalTests:'发票合计',StorageTests:'本地存储',NetworkErrorTests:'网络异常处理',RegionTests:'地点识别',RateTableTests:'美国寄中国价格表',PoundBillingTests:'按磅计费',UsToChinaQuoteTests:'美国寄中国报价',ImportTaxTests:'中国进口税',ChatDirectionTests:'对话识别寄件方向',HandoffChatTests:'转人工对话',HandoffHTTPTests:'客服后台接口',AddressParsingTests:'地址粘贴识别',EstimateWithoutZipTests:'无邮编估算',AddressHTTPTests:'地址接口'};
  $('evaluation-output').innerHTML = '<div class="eval-grid"><article class="card eval-stat"><small>已记录的 Python 组件测试</small><strong>' + e.passed + ' / ' + e.total + '</strong><span>不等同于完整用户任务准确率</span></article><article class="card eval-stat"><small>线上模型比较（满分 ' + esc(e.model_comparison?.arms?.tools?.max_score ?? '') + '）</small><strong>' + (e.model_comparison ? '工具 ' + esc(e.model_comparison.arms.tools.score) + ' · 检索 ' + esc(e.model_comparison.arms.rag.score) + ' · 仅模型 ' + esc(e.model_comparison.arms.baseline.score) : '尚未运行') + '</strong><span>' + (e.model_comparison ? esc(e.model_comparison.model) + '，12 个合成案例，开发者评分' : '模型协议使用模拟响应检查') + '</span></article><article class="card eval-stat"><small>结果日期</small><strong>' + esc(e.generated_at?.slice(0,10)) + '</strong><span>固定开发案例，非独立测试集</span></article></div><article class="card"><h2>组件检查</h2><div class="table-scroll"><table class="eval-table"><thead><tr><th>检查范围</th><th>通过／总数</th></tr></thead><tbody>' + Object.entries(e.categories || {}).map(([key,v]) => '<tr><td>' + esc(labels[key] || key) + '</td><td>' + v.passed + ' / ' + v.total + '</td></tr>').join('') + '</tbody></table></div></article><article class="card"><h2>检索比较</h2><p>' + esc(e.retrieval?.count) + ' 条开发问题。结果只反映这组固定问题。</p><table class="eval-table"><thead><tr><th>方法</th><th>Top 1</th><th>Top 3</th></tr></thead><tbody>' + Object.entries(e.retrieval?.methods || {}).map(([key,v]) => '<tr><td>' + esc(key) + '</td><td>' + v.top1 + ' / ' + e.retrieval.count + '</td><td>' + v.top3 + ' / ' + e.retrieval.count + '</td></tr>').join('') + '</tbody></table></article>';
}
function documentReadyToExport() {
  if (dirty('rates')) throw new Error(tr('包裹信息有未保存修改，请先保存并估算，或放弃该页修改，再预览文件。', 'The parcel details have unsaved changes. Save and compare rates, or discard them, before previewing.'));
}
async function saveDocuments() { await action('/api/documents/check', {fields:fieldsForSave('documents')}, 'documents'); }
function openPrintable(kind) {
  documentReadyToExport();
  const url = (kind === 'summary' ? '/api/export/summary' : '/api/document') + '?id=' + encodeURIComponent(task.id) + (kind === 'summary' ? (language === 'en' ? '&lang=en' : '') : '&kind=' + kind);
  const title = kind === 'summary' ? tr('寄件准备清单', 'Shipping checklist') : kind === 'invoice' ? tr('商业发票草稿', 'Commercial invoice draft') : tr('装箱单草稿', 'Packing list draft');
  $('printable-preview')?.remove();
  const card = document.createElement('article'); card.id = 'printable-preview'; card.className = 'card printable-preview';
  card.innerHTML = '<div class="card-head"><h2>' + title + '</h2><a class="text-button" target="_blank" rel="noopener" href="' + esc(url) + '">' + tr('在新标签中打开／打印 ↗', 'Open or print in a new tab ↗') + '</a></div><iframe title="' + title + '" src="' + esc(url) + '"></iframe>';
  $(kind === 'summary' ? 'summary-output' : 'document-output').append(card);
  card.scrollIntoView({block:'start',behavior:'smooth'});
}

// Events are attached once; result cards use delegated handlers after rendering.

// A "how it works" tag for a later step opens that page only when the current shipment goes the same way and has got
// that far; otherwise it starts the shipment from the first step, in that direction, and says why.
function flowStepLink(link) {
  const direction = link.dataset.directionPick, needs = link.dataset.needs || '';
  const sameWay = (task?.fields?.direction || 'cn_us') === direction;
  const reached = needs === 'service' ? Boolean(task?.selected_service) : needs === 'ready' ? Boolean(task?.progress?.ready_for_summary) : true;
  if (sameWay && reached) { go(link.dataset.view, true); return; }
  run(tr('正在打开寄件…', 'Opening the shipment…'), async () => {
    if (!sameWay && taskStarted(task)) await switchTo(await api('/api/tasks', {}));
    go('rates', true);
    document.querySelector('[data-direction="' + direction + '"]')?.click();
    if (needs) toast(tr('这一步要先填好包裹信息、选好渠道，先从这里开始。', 'That step comes after the parcel details and a chosen line, so start here.'));
  });
}
// "开始寄件" on the home page starts a blank shipment when the current one already has details;
// earlier shipments stay under Recent activity.
const STARTED_FIELDS = ['origin_province', 'destination_city', 'destination_state', 'destination_zip', 'goods', 'weight_kg'];
const taskStarted = current => Boolean(current?.selected_service || STARTED_FIELDS.some(key => current?.fields?.[key]));
for (const link of all('[data-view]')) {
  link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if ('directionPick' in link.dataset && !('startNew' in link.dataset)) { flowStepLink(link); return; }
    // The home "how it works" tags can also set the direction (US → China opens the form that way round).
    const pickDirection = () => { if (link.dataset.directionPick) document.querySelector('[data-direction="' + link.dataset.directionPick + '"]')?.click(); };
    if ('startNew' in link.dataset && taskStarted(task)) {
      run(tr('正在新建寄件…', 'Starting a new shipment…'), async () => { await switchTo(await api('/api/tasks', {})); go(link.dataset.view, true); pickDirection(); });
      return;
    }
    go(link.dataset.view, true);
    pickDirection();
  });
}
window.addEventListener('popstate', () => go(viewForPath(), true, false));
go(viewForPath(), false, false);
$('close-assistant').onclick = closeAssistant;
document.addEventListener('keydown', event => {
  if ($('assistant-drawer').hidden) return;
  if (event.key === 'Escape' && headerPanel) { const opener = headerPanel === 'cart' ? $('open-cart') : $('open-orders'); closeHeaderPanel(); opener.focus(); return; }
  if (event.key === 'Escape' && (!assistant.classList.contains('assistant-inline') || assistant.contains(document.activeElement))) { closeAssistant(); return; }
  if (event.key !== 'Tab' || !smallScreen.matches) return;
  const focusable = [...$('assistant-drawer').querySelectorAll('button, a[href], input, select, textarea, summary')]
    .filter(element => !element.disabled && element.getClientRects().length);
  const first = focusable[0], last = focusable.at(-1);
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
});

document.addEventListener('click', event => {
  const panelButton = event.target.closest('[data-header-panel]');
  if (panelButton) { openHeaderPanel(panelButton.dataset.headerPanel); return; }
  const tab = event.target.closest('[data-order-tab]');
  if (tab) { orderTab = tab.dataset.orderTab; renderHeaderPanel(); return; }
  const panelGo = event.target.closest('[data-panel-go]');
  if (panelGo) { closeHeaderPanel(); go(panelGo.dataset.panelGo, true); return; }
  const unselect = event.target.closest('[data-unselect]');
  if (unselect) {
    run(tr('正在移出购物车…', 'Removing…'), async () => {
      const id = unselect.dataset.unselect;
      const target = id === task.id ? task : await api('/api/task?id=' + encodeURIComponent(id));
      const data = await api('/api/unselect', {id, version:target.version});
      if (id === task.id) { task = data.task; render(); }
      await refreshHistory();
      toast(tr('已移出购物车，寄件还在订单里', 'Removed from the cart; the shipment is still in Orders'));
    });
    return;
  }
  if (headerPanel && !event.target.closest('#header-panel')) closeHeaderPanel();
  else if (headerPanel && event.target.closest('[data-history-id]')) closeHeaderPanel();
  const ask = event.target.closest('[data-ask]');
  if (ask) { openAssistant(ask); return; }
  if (event.target.closest('[data-model-settings]')) { openModelSettings(); return; }
  if (event.target.closest('[data-next-quotes]')) {
    if (smallScreen.matches) closeAssistant();
    $('quote-output').scrollIntoView({behavior:reducedMotion.matches ? 'auto' : 'smooth', block:'start'}); $('quote-output').focus({preventScroll:true});
    return;
  }
  const trackNumber = event.target.closest('[data-track-number]');
  if (trackNumber) {
    if (smallScreen.matches) closeAssistant();
    go('tracking', true);
    $('tracking-number').value = trackNumber.dataset.trackNumber;
    $('tracking-form').requestSubmit();
    return;
  }
  const nextView = event.target.closest('[data-next-view]');
  if (nextView) {
    if (smallScreen.matches) closeAssistant();
    go(nextView.dataset.nextView, true);
    return;
  }
  if (event.target.closest('[data-form-updates]')) {
    if (smallScreen.matches) closeAssistant();
    go(currentView === 'documents' ? 'documents' : 'rates', true);
    return;
  }
  const entry = event.target.closest('[data-history-id]');
  if (entry) {
    run(tr('正在打开记录…', 'Opening record…'), async () => {
      if (entry.dataset.historyId !== task.id) await switchTo(await api('/api/task?id=' + encodeURIComponent(entry.dataset.historyId)));
      go(entry.dataset.historyView, true);
      if (entry.dataset.historyView === 'tracking') {
        sampleTracking = null;
        renderTracking();
        revealResult('tracking-output');
      }
    });
    return;
  }
  const goButton = event.target.closest('[data-go]');
  if (goButton) { go(goButton.dataset.go, true); return; }
  const choose = event.target.closest('[data-select]');
  if (choose) run(tr('正在保存参考方案…', 'Saving your choice…'), async () => {
    if (dirty('rates')) throw new Error(tr('请先保存包裹修改并重新估算。', 'Save the parcel changes and compare rates again first.'));
    await action('/api/select', {service:choose.dataset.select}); go('documents', true);
  });
  const issueButton = event.target.closest('[data-issue]');
  if (issueButton) {
    const element = issueElement(task.checks.issues[Number(issueButton.dataset.issue)]);
    if (element) { element.focus(); element.scrollIntoView({block:'center',behavior:'smooth'}); }
  }
  if (event.target.closest('#print-summary')) run(tr('正在打开准备清单…', 'Opening the checklist…'), async () => {
    if (dirty('documents')) throw new Error(tr('单证有未保存修改，请先保存并检查。', 'You have unsaved changes; save and check first.'));
    openPrintable('summary');
  });
});
for (const [kind, form] of Object.entries(forms)) {
  // Paste boxes are scratch space, not shipment fields.
  const remember = event => { if (!event.target.closest('.paste-box')) rememberDraft(kind); };
  form.addEventListener('input', remember); form.addEventListener('change', remember);
}
$('chat-message').addEventListener('input', () => { if (task) storageSet('parcel-chat-draft:' + task.id, $('chat-message').value); });
$('chat-form').onsubmit = event => {
  event.preventDefault(); const message = $('chat-message').value.trim(); if (!message || busy) return;
  chatPending = true;
  // The message appears in the chat at once and the box empties; if sending fails, the text goes back in the box.
  const before = (task.messages || []).length;
  sentMessage = message; $('chat-message').value = ''; renderMessages();
  run(handoffOpen() ? tr('正在发送…', 'Sending…') : tr('正在回复…', 'Replying…'), async () => {
    try {
      // On the Recipient and items page, unsaved form edits are saved (and checked) first, so the assistant sees
      // what the customer just typed, e.g. for "can you check my documents?".
      if (currentView === 'documents' && dirty('documents')) await saveDocuments();
      const data = await api('/api/chat', {id:task.id, version:task.version, message, page:currentView});
      // The reply has arrived: drop the placeholder and type out the new answer.
      sentMessage = null; revealFrom = before; task = data.task; render(); updateCurrentHistory();
      storageRemove('parcel-chat-draft:' + task.id);
    } catch (error) {
      sentMessage = null; revealFrom = null; $('chat-message').value = message; renderMessages(); throw error;
    }
  }).finally(() => { chatPending = false; sentMessage = null; revealFrom = null; $('chat-pending').hidden = true; });
};
$('chat-message').onkeydown = event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); $('chat-form').requestSubmit(); } };
all('[data-message]').forEach(button => {
  button.onclick = () => {
    $('chat-message').value = tr(button.dataset.message, button.dataset.messageEn);
    $('chat-message').dispatchEvent(new Event('input'));
    $('chat-message').focus();
  };
});
$('rate-form').onsubmit = event => {
  event.preventDefault();
  const problems = rateProblems();
  if (problems.length) {
    showRateProblems(problems);
    formError('rates', tr('还有 ' + problems.length + ' 处没填好，已在表单里标出来。', problems.length + ' field(s) need attention; they are marked in the form.'));
    return;
  }
  run(tr('正在比较运费…', 'Comparing rates…'), async () => { await action('/api/quote', {fields:fieldsForSave('rates')}, 'rates'); revealResult('quote-output'); }, 'rates'); };
// When everything checks out, go straight on to the checklist; otherwise stay so the marked fields can be fixed.
$('document-form').onsubmit = event => { event.preventDefault(); run(tr('正在保存并核对文件…', 'Saving and checking…'), async () => {
  await saveDocuments();
  rememberParties();
  if (task.checks && !task.checks.issues?.length) { go('summary', true); toast(tr('信息已保存，请确认准备清单', 'Saved. Please review your checklist')); }
}, 'documents'); };
$('discard-rates').onclick = () => { if (!busy) discardDraft('rates'); };
$('discard-documents').onclick = () => { if (!busy) discardDraft('documents'); };
$('add-item').onclick = () => { itemRow(); rememberDraft('documents'); };
// "几件衣服，还有点零食和一瓶面霜" → three invoice lines, since customs wants one kind of item per line.
$('use-goods').onclick = () => {
  if (!task.fields.goods) { toast(tr('请先在需求中填写货品描述。', 'Add the parcel contents on the shipping page first.'), true); return; }
  const rows = () => [...$('item-rows').rows];
  const existing = new Set(rows().map(row => row.querySelector('[data-field="description"]').value.trim()).filter(Boolean));
  const parts = suggestedItems().filter(item => !existing.has(item.description));
  if (!parts.length) { toast(tr('这些货品已经在明细里了。', 'These items are already listed.')); return; }
  for (const part of parts) {
    const blank = rows().find(row => !row.querySelector('[data-field="description"]').value.trim());
    if (blank) { blank.querySelector('[data-field="description"]').value = part.description; if (part.quantity) blank.querySelector('[data-field="quantity"]').value = part.quantity; }
    else itemRow(part);
  }
  rememberDraft('documents');
  toast(parts.length > 1 ? tr('已按物品分成 ' + parts.length + ' 行，请填写数量和单价。', 'Split into ' + parts.length + ' lines; add quantities and prices.')
    : tr('已带入货品，请填写数量和单价。', 'Item added; add the quantity and price.'));
};
for (const kind of ['invoice','packing']) {
  $('export-' + kind).onclick = () => run(tr('正在保存并准备文件预览…', 'Saving and preparing the preview…'), async () => {
    documentReadyToExport(); await saveDocuments(); openPrintable(kind);
    if (task.checks?.issues.length) toast(tr('草稿含未完成项，已在预览中列出。', 'The draft has open items; they are listed in the preview.'));
  }, 'documents');
  $('import-' + kind).onchange = event => {
    const file = event.target.files[0]; event.target.value = ''; if (!file) return;
    run(tr('正在导入 CSV 明细…', 'Importing the CSV…'), async () => {
      if (file.size > 100000) throw new Error(tr('CSV 请控制在100KB内。', 'Keep the CSV under 100 KB.'));
      await action('/api/import', {kind, text:await file.text(), fields:fieldsForSave('documents')}, 'documents');
      toast(tr('明细已导入，请检查数量和价格。', 'Items imported; check the quantities and prices.'));
    }, 'documents');
  };
}
// People paste numbers with spaces ("7946 1234 5678") or type a question instead; explain instead of a browser pop-up.
function trackingNumberProblem(number) {
  if (!number) return tr('请输入运单号。', 'Enter a tracking number.');
  if (/[\u4e00-\u9fff]/.test(number) || !/^[A-Za-z0-9_-]+$/.test(number))
    return tr('运单号只有字母和数字，请检查有没有多打的字。想问问题，可以点右上角的“在线客服”。', 'A tracking number has only letters and digits. To ask a question, use Customer service at the top right.');
  if (number.length < 8) return tr('这个单号太短了。FedEx 运单号一般是 12 位数字，请核对一下。', 'That number looks too short. FedEx numbers usually have 12 digits.');
  if (number.length > 40) return tr('这个单号太长了，请只填一个运单号。', 'That is too long; enter one tracking number.');
  return '';
}
$('tracking-form').onsubmit = event => {
  event.preventDefault();
  const number = $('tracking-number').value.replace(/[\s\u3000]+/g, '').toUpperCase();
  $('tracking-number').value = number;
  if (number === previewTracking.tracking_number) {
    showTrackingPreview();
    return;
  }
  const problem = trackingNumberProblem(number);
  formError('tracking', problem);
  if (problem) { $('tracking-number').focus(); return; }
  run(tr('正在向快递公司查询，新单号第一次查可能要 20–30 秒…', 'Asking the carrier; a new number can take 20–30 seconds…'), async () => {
    await action('/api/track', {number, allow_live:true});
    sampleTracking = null;
    renderTracking();
    revealResult('tracking-output');
  }, 'tracking');
};
$('step-quotes').onclick = () => revealResult('quote-output');
function showTrackingPreview() {
  if (!task) return;
  formError('tracking', '');
  sampleTracking = previewTracking;
  renderTracking();
  revealResult('tracking-output');
}
if ($('track-preview')) $('track-preview').onclick = showTrackingPreview;
$('search-form').onsubmit = event => { event.preventDefault(); run(tr('正在检索资料…', 'Searching…'), async () => { renderCards((await api('/api/search', {query:$('search-query').value, method:$('search-method').value})).results); knowledgeLoaded = true; }); };
$('new-task').onclick = () => run(tr('正在新建寄件任务…', 'Starting a new shipment…'), async () => { await switchTo(await api('/api/tasks', {})); go('rates', true); toast(tr('新寄件已创建', 'New shipment created')); });
$('task-history').onchange = () => run(tr('正在载入已有任务…', 'Loading the shipment…'), async () => { const id = $('task-history').value; try { if (id !== task.id) await switchTo(await api('/api/task?id=' + encodeURIComponent(id))); go('rates', true); } catch (error) { $('task-history').value = task.id; throw error; } });

function renderModelSettings() {
  const configured = !!modelSettings?.configured;
  $('open-model-settings').textContent = configured ? tr('设置', 'Settings') : tr('连接 AI', 'Connect AI');
  $('model-name').value = modelSettings?.model || '';
  $('model-base-url').value = modelSettings?.base_url || 'https://api.openai.com/v1';
  $('model-api-style').value = modelSettings?.api_style || 'responses';
  $('model-key').required = !modelSettings?.has_api_key;
  $('model-key').placeholder = modelSettings?.has_api_key ? tr('留空保留现有密钥', 'Leave blank to keep your key') : tr('填写该服务的 API Key', 'Enter the provider’s API key');
  $('model-settings-status').textContent = '';
}
/* ---- Shipping form helpers: place recognition, units, box presets, inline checks, address paste ---- */
const LB_KG = 0.45359237, INCH_CM = 2.54;
const USPS_LOOKUP = 'https://tools.usps.com/zip-code-lookup.htm?byaddress';
const roundTo = (value, digits) => Math.round(value * 10 ** digits) / 10 ** digits;
units.weight = storageGet('parcel-weight-unit') === 'lb' ? 'lb' : 'kg';
units.size = storageGet('parcel-size-unit') === 'in' ? 'in' : 'cm';
const rateField = name => forms.rates.elements[name];
const measureViews = () => all('#rate-form [data-measure]');
const hint = (cls, html) => '<span class="' + cls + '">' + html + '</span>';

function toStored(name, shown) {
  if (shown === '' || shown == null || !Number.isFinite(Number(shown))) return '';
  const value = Number(shown);
  // Keep enough precision that 7 lb → kg → lb comes back as 7, not 7.01.
  if (name === 'weight_kg') return String(units.weight === 'lb' ? roundTo(value * LB_KG, 3) : value);
  return String(units.size === 'in' ? roundTo(value * INCH_CM, 2) : value);
}
function toShown(name, stored) {
  if (stored === '' || stored == null) return '';
  const value = Number(stored);
  if (name === 'weight_kg') return String(roundTo(units.weight === 'lb' ? value / LB_KG : value, 2));
  return String(roundTo(units.size === 'in' ? value / INCH_CM : value, units.size === 'in' ? 2 : 1));
}
const usCn = () => rateField('direction').value === 'us_cn';
const PASTE_EXAMPLES = {
  cn:['例如：张三，13800000000，浙江省杭州市西湖区文三路 123 号', 'e.g. Zhang San, 13800000000, 123 Wensan Rd, Xihu, Hangzhou, Zhejiang'],
  us:['例如：John Smith, 123 Main St, Los Angeles, CA 90012, (213) 555-0198', 'e.g. John Smith, 123 Main St, Los Angeles, CA 90012']
};
function renderDirection() {
  const reverse = usCn();
  for (const button of all('[data-direction]')) button.setAttribute('aria-pressed', String(button.dataset.direction === rateField('direction').value || (!rateField('direction').value && button.dataset.direction === 'cn_us')));
  forms.rates.classList.toggle('us-cn', reverse);
  all('[data-us-cn-only]').forEach(el => { el.hidden = !reverse; });
  all('[data-cn-us-only]').forEach(el => { el.hidden = reverse; });
  const from = tr('从哪里寄', 'Ship from'), to = tr('寄到哪里', 'Ship to');
  forms.rates.querySelector('[data-side-title="cn"]').textContent = reverse ? to : from;
  forms.rates.querySelector('[data-side-title="us"]').textContent = reverse ? from : to;
  for (const button of forms.rates.querySelectorAll('[data-side-paste]')) button.textContent = tr('粘贴地址识别', 'Paste an address');
  // Documents: the sender is in China for China → US, and in the US for US → China.
  const sides = reverse ? {sender:'us', recipient:'cn'} : {sender:'cn', recipient:'us'};
  for (const [who, kind] of Object.entries(sides)) {
    const box = $('paste-doc-' + who);
    box.dataset.parseKind = kind;
    box.querySelector('textarea').placeholder = tr(...PASTE_EXAMPLES[kind]);
    const hints = kind === 'us'
      ? {name:[null, ['例如 Wang Xiaoming', 'e.g. Wang Xiaoming']],
         phone:[null, null],
         address:[null, ['例如 1 Main St, Apt 2B, Boston, MA 02110', 'e.g. 1 Main St, Apt 2B, Boston, MA 02110']]}
      : {name:[null, ['例如 李华', 'e.g. Li Hua']], phone:[null, null],
         address:[null, ['例如 上海市浦东新区示例路 88 号 301 室', 'e.g. Room 301, 88 Example Rd, Pudong, Shanghai']]};
    // An empty phone starts at +1 on both sides; the customer can switch it to +86.
    document.querySelector('[data-phone="' + who + '_phone"]').dataset.defaultCode = '+1';
    renderSavedParties();
    syncPhoneViews();
    for (const [field, [label, example]] of Object.entries(hints)) {
      const input = field === 'phone' ? document.querySelector('[data-phone="' + who + '_phone"] .phone-number') : forms.documents.elements[who + '_' + field];
      if (input && example) input.placeholder = tr(...example);
      const hint = document.querySelector('[data-lang-hint="' + who + '_' + field + '"]');
      if (hint) hint.textContent = label ? tr('（' + label[0] + '）', ' (' + label[1] + ')') : '';
    }
    document.querySelector('[data-party-title="' + who + '"]').textContent = who === 'sender'
      ? (kind === 'cn' ? tr('寄件人（中国）', 'Sender (China)') : tr('寄件人（美国）', 'Sender (US)'))
      : (kind === 'us' ? tr('收件人（美国）', 'Recipient (US)') : tr('收件人（中国）', 'Recipient (China)'));
  }
}
function setDirection(direction) {
  if (rateField('direction').value === direction) return;
  rateField('direction').value = direction;
  // Units stay as the person chose them: switching direction must never silently turn "4 kg" into "4 lb".
  syncMeasureViews(true); lastDestination = null;
  rememberDraft('rates'); renderRateHints();
}
function syncMeasureViews(force = false) {
  for (const view of measureViews()) {
    const stored = rateField(view.dataset.measure).value;
    // Keep what was typed when it already means the stored value (so 10 lb never turns into 10.01 lb).
    if (force || toStored(view.dataset.measure, view.value) !== stored) view.value = toShown(view.dataset.measure, stored);
  }
}
function renderUnits() {
  for (const button of all('[data-weight-unit]')) button.setAttribute('aria-pressed', String(button.dataset.weightUnit === units.weight));
  for (const button of all('[data-size-unit]')) button.setAttribute('aria-pressed', String(button.dataset.sizeUnit === units.size));
  for (const label of all('[data-unit-label="weight"]')) label.textContent = units.weight;
  for (const label of all('[data-unit-label="size"]')) label.textContent = units.size;
  for (const view of measureViews()) view.step = view.dataset.measure === 'weight_kg' ? '0.01' : units.size === 'in' ? '0.01' : '0.1';
}
function renderMeasureHint() {
  const element = $('measure-hint'); if (!element) return;
  const [weight, length, width, height] = ['weight_kg', 'length_cm', 'width_cm', 'height_cm'].map(name => Number(rateField(name).value) || 0);
  const parts = [];
  if (weight && length && width && height && usCn()) {
    const up = value => Math.max(1, Math.ceil(value - 0.02));
    const inches = [length, width, height].map(cm => up(cm / INCH_CM)), actual = up(weight / LB_KG);
    const dimensional = Math.ceil(inches[0] * inches[1] * inches[2] / 139), billable = Math.max(actual, dimensional);
    if (units.weight === 'kg') parts.push(tr('约 ', 'About ') + roundTo(weight / LB_KG, 1) + ' lb');
    parts.push(tr('计费重量 ', 'Billable weight ') + '<strong>' + billable + ' lb</strong>' + (dimensional > actual
      ? tr('（箱子较大，按体积算，比实际重量重；换小一点的箱子能省钱）', ' (the box is large, so it is charged by size; a smaller box costs less)') : ''));
    const sides = [...inches].sort((a, b) => b - a);
    if (sides[0] > 96 || sides[0] + 2 * (sides[1] + sides[2]) > 130 || actual > 110)
      parts.push(hint('hint-warn', tr('超出普通包裹尺寸或重量，需单独询价。', 'Oversized or overweight; ask the carrier for a price.')));
    else if (billable > 100) parts.push(hint('hint-warn', tr('超过 100 磅，需单独询价。', 'Over 100 lb; ask the carrier for a price.')));
  } else if (weight && length && width && height) {
    const volumetric = length * width * height / 5000;
    const billable = Math.ceil(Math.max(weight, volumetric) * 2) / 2;
    if (units.weight === 'lb') parts.push(tr('约 ', 'About ') + roundTo(weight, 2) + ' kg');
    parts.push(tr('计费重量 ', 'Billable weight ') + '<strong>' + billable + ' kg</strong>' + (volumetric > weight
      ? tr('（箱子较大，按体积算，比实际重量重；换小一点的箱子能省钱）', ' (the box is large, so it is charged by size; a smaller box costs less)') : ''));
    const sides = [length, width, height].sort((a, b) => b - a);
    if (sides[0] > 121 || sides[1] > 76 || sides[0] + 2 * (sides[1] + sides[2]) > 266)
      parts.push(hint('hint-warn', tr('超出普通包裹尺寸，需单独询价。', 'Larger than a standard parcel; ask the carrier for a price.')));
    else if (billable > 20.5)
      parts.push(hint('hint-warn', tr('超过 20.5 kg，需单独询价。', 'Over 20.5 kg; ask the carrier for a price.')));
  }
  element.innerHTML = parts.join(' · ');
}
function originMatch(text) {
  text = String(text || '').trim();
  if (!text || !regions) return null;
  const lower = text.toLowerCase(); let best = null;
  for (const province of regions.provinces) {
    const terms = [[province.full, null], [province.name, null], [province.en, null], ...province.cities.map(city => [city, city]),
      ...Object.entries(province.pinyin || {}).map(([city, pinyin]) => [pinyin, city])];
    for (const [term, city] of terms) {
      const index = /^[a-z ]+$/i.test(term) ? lower.search(new RegExp('\\b' + term.toLowerCase() + '\\b')) : text.indexOf(term);
      if (index >= 0 && (!best || index < best.index || (index === best.index && term.length > best.term.length))) best = {index, term, province, city};
    }
  }
  return best;
}
function renderOriginHint() {
  const element = $('origin-hint'); if (!element) return;
  const text = rateField('origin_province').value.trim();
  const match = originMatch(text);
  if (!text || !regions) { element.innerHTML = ''; return; }
  if (!match) { element.innerHTML = hint('hint-warn', tr('没有找到这个地方，请换个写法，例如 浙江、杭州。', 'Place not found; try e.g. Zhejiang or Hangzhou.')); return; }
  const place = tr(match.province.full + (match.city ? ' · ' + match.city : ''), match.province.en + (match.city ? ' · ' + ((match.province.pinyin || {})[match.city] || match.city) : ''));
  element.innerHTML = '';
}
function stateLabel(code) {
  const state = regions?.states.find(row => row.code === code);
  return state ? tr(state.zh + ' ' + code, state.name + ' (' + code + ')') : code || '';
}
function destinationInput() {
  const state = rateField('destination_state');
  return {city:rateField('destination_city').value.trim() || null,
    // A state filled in automatically follows the city or ZIP; one the user picked is kept.
    state:state.dataset.auto ? null : state.value || null,
    zip:rateField('destination_zip').value.trim() || null};
}
function scheduleDestination() { clearTimeout(destinationTimer); destinationTimer = setTimeout(() => refreshDestination(), 250); }
async function refreshDestination() {
  const body = destinationInput(), seq = ++destinationSeq;
  if (!body.city && !body.state && !body.zip) { lastDestination = null; renderDestinationHint(); return null; }
  if (body.zip && !/^\d{5}(-\d{4})?$/.test(body.zip)) { lastDestination = {invalidZip:true}; renderDestinationHint(); return null; }
  try {
    const result = await api('/api/destination', body);
    if (seq !== destinationSeq) return null;
    lastDestination = result; renderDestinationHint(); return result;
  } catch { return null; }
}
function renderDestinationHint() {
  const element = $('destination-hint'); if (!element) return;
  const result = lastDestination;
  if (!result) { element.innerHTML = ''; return; }
  if (result.invalidZip) { element.innerHTML = hint('hint-warn', tr('邮编应为 5 位数字。', 'A ZIP code has 5 digits.')); return; }
  if (result.conflict) {
    element.innerHTML = hint('hint-error', '⚠ ' + esc(result.conflict) + tr('。', '.')) +
      ' <button type="button" class="text-button" data-dest-fix>' + tr('以邮编为准', 'Use the ZIP code') + '</button>';
    return;
  }
  if (!result.recognized) {
    element.innerHTML = hint('hint-warn', tr('没有找到“' + esc(result.city || '') + '”，请换个写法，例如 Los Angeles 或 CA。',
      'Could not find "' + esc(result.city || '') + '"; try e.g. Los Angeles or CA.'));
    return;
  }
  // Only a ZIP shortcut for China → US; the state already shows in the select.
  if (usCn() || result.basis === 'zip') { element.innerHTML = ''; return; }
  let html = '';
  if (result.zip_suggestion) html += '<button type="button" class="text-button" data-zip-suggest="' + esc(result.zip_suggestion) + '">' +
    tr('填入常见邮编 ' + esc(result.zip_suggestion), 'Use common ZIP ' + esc(result.zip_suggestion)) + '</button> · ';
  html += '<a href="' + USPS_LOOKUP + '" target="_blank" rel="noopener">' + tr('查邮编', 'Find ZIP code') + ' ↗</a>';
  element.innerHTML = html;
}
async function settleDestination(source) {
  const result = await refreshDestination();
  if (!result) return;
  const city = rateField('destination_city'), state = rateField('destination_state');
  let changed = false;
  if (source === 'city' && result.city_is_state && result.state) {
    city.value = ''; state.value = result.state; delete state.dataset.auto; changed = true;
  } else {
    if (source === 'city' && result.city && city.value.trim() && result.city !== city.value.trim() && !result.conflict) { city.value = result.city; changed = true; }
    if (result.state && !result.conflict && (!state.value || state.dataset.auto) && state.value !== result.state) { state.value = result.state; state.dataset.auto = '1'; changed = true; }
    if (!result.state && state.dataset.auto && state.value) { state.value = ''; delete state.dataset.auto; changed = true; }
  }
  if (changed) { rememberDraft('rates'); renderRateHints(); }
}
async function useZipForDestination() {
  // The ZIP code wins: take its state, and drop the city too if it still disagrees.
  const state = rateField('destination_state'), city = rateField('destination_city');
  if (lastDestination?.state) { state.value = lastDestination.state; state.dataset.auto = '1'; }
  rememberDraft('rates');
  const result = await refreshDestination();
  if (result?.conflict && city.value) { city.value = ''; rememberDraft('rates'); }
  settleDestination('zip');
}
function renderRateHints() {
  if (!task || !forms.rates) return;
  renderDirection(); renderOriginHint(); renderMeasureHint(); renderUnits(); scheduleDestination();
}
function syncRateExtras() { syncMeasureViews(); renderRateHints(); }
// Suggestions follow the page language: English shows pinyin and English names, so nothing Chinese pops up in English.
function provinceKind(province) {
  const suffix = province.full.slice(province.name.length);
  return suffix === '市' ? 'Municipality' : suffix === '省' ? 'Province' : suffix.endsWith('自治区') ? 'Autonomous Region' : 'China';
}
function buildPlaceLists() {
  if (!regions) return;
  const en = language === 'en', option = (value, label) => '<option value="' + esc(value) + '" label="' + esc(label) + '">';
  $('origin-list').innerHTML = regions.provinces.flatMap(province => [
    en ? option(province.en, province.en + ' ' + provinceKind(province)) : option(province.name, province.full),
    ...province.cities.map(city => en ? option((province.pinyin || {})[city] || city, province.en) : option(city, province.full))
  ]).join('');
  $('city-list').innerHTML = regions.cities.map(city => option(city.name, en ? city.state : (city.zh ? city.zh + ' · ' : '') + city.state)).join('') +
    regions.states.map(state => en ? option(state.name, state.code) : option(state.zh, state.code + ' · ' + state.name)).join('');
}
// A saved Chinese place name, shown in English where the page is in English (task history).
function placeText(text) {
  if (language !== 'en' || !regions || !text) return text;
  for (const province of regions.provinces) {
    if (text === province.name || text === province.full) return province.en;
    const city = province.cities.find(name => text === name || text === name + '市');
    if (city) return (province.pinyin || {})[city] || text;
  }
  const usCity = regions.cities.find(city => (city.aliases || []).includes(text));
  if (usCity) return usCity.name;
  const state = regions.states.find(row => row.zh === text);
  return state ? state.name : text;
}

function rateProblems() {
  const values = formValues('rates'), problems = [];
  const reverse = usCn();
  if (!values.origin_province) problems.push(['origin_province', reverse ? tr('请填写寄到中国哪里（省份或城市）。', 'Enter where in China it goes.') : tr('请填写从哪里寄（省份或城市）。', 'Enter where the parcel ships from.')]);
  if (!values.destination_city && !values.destination_state && !values.destination_zip)
    problems.push(['destination_city', reverse ? tr('请填写从美国哪里寄：城市、州或邮编，写一个就行。', 'Enter the US city, state or ZIP code it ships from.') : tr('请填写寄到哪里：城市、州或邮编，写一个就行。', 'Enter a US city, state or ZIP code.')]);
  if (values.destination_zip && !/^\d{5}(-\d{4})?$/.test(values.destination_zip))
    problems.push(['destination_zip', tr('邮编是 5 位数字，例如 90012。', 'A ZIP code has 5 digits, e.g. 90012.')]);
  if (!values.goods) problems.push(['goods', tr('请写清楚寄什么，例如 棉质 T 恤。', 'Describe the contents, e.g. cotton T-shirts.')]);
  if (!(values.weight_kg > 0)) problems.push(['weight_kg', tr('请填写包裹重量。', 'Enter the parcel weight.')]);
  const sizes = ['length_cm', 'width_cm', 'height_cm'].filter(name => !(values[name] > 0));
  if (sizes.length) problems.push(['dimensions', tr('请填写外箱的长、宽、高，或点一个常用尺寸。', 'Enter length, width and height, or pick a common size.'), sizes]);
  return problems;
}
function rateFieldTargets(name, sizes) {
  if (name === 'dimensions') return sizes.map(size => forms.rates.querySelector('[data-measure="' + size + '"]'));
  if (name === 'weight_kg') return [forms.rates.querySelector('[data-measure="weight_kg"]')];
  return [rateField(name)];
}
function markRateField(name, message, sizes = []) {
  const targets = rateFieldTargets(name, sizes).filter(Boolean);
  targets.forEach(el => { el.classList.add('field-invalid'); el.setAttribute('aria-invalid', 'true'); el.dataset.errorFor = name; });
  if (!message || !targets.length) return;
  const anchor = name === 'dimensions' ? forms.rates.querySelector('.dimension-grid') : targets[0].closest('.input-unit, .input-icon') || targets[0];
  const error = document.createElement('span'); error.className = 'field-error'; error.dataset.errorFor = name; error.textContent = message;
  anchor.after(error);
}
function showRateProblems(problems) {
  clearFieldErrors(forms.rates);
  problems.forEach(([name, message, sizes]) => markRateField(name, message, sizes));
  const first = forms.rates.querySelector('.field-invalid');
  if (first) { first.focus({preventScroll:true}); first.scrollIntoView({block:'center', behavior:'smooth'}); }
}
function clearRateError(element) {
  const name = element.dataset?.errorFor; if (!name) return;
  forms.rates.querySelectorAll('[data-error-for="' + CSS.escape(name) + '"]').forEach(el => {
    if (el.classList.contains('field-error')) el.remove();
    else { el.classList.remove('field-invalid'); el.removeAttribute('aria-invalid'); delete el.dataset.errorFor; }
  });
  const left = new Set([...forms.rates.querySelectorAll('.field-invalid')].map(el => el.dataset.errorFor)).size;
  formError('rates', left ? tr('还有 ' + left + ' 处没填好，已在表单里标出来。', left + ' field(s) need attention; they are marked in the form.') : '');
}

function setFormField(form, name, value, overwrite) {
  const element = form.elements[name];
  if (!element || value == null || value === '') return false;
  const current = element.value.trim();
  if (current === String(value) || (!overwrite && current)) return false;
  element.value = value; if (name.endsWith('_phone')) syncPhoneViews(); return true;
}
function warningText(row) { return typeof row === 'string' ? row : tr(row.zh, row.en); }
function applyParsedAddress(kind, context, parsed) {
  const who = (kind === 'cn') === !usCn() ? 'sender' : 'recipient', docChanged = [], rateChanged = [], differs = [];
  for (const field of ['name', 'phone', 'email', 'address'])
    if (setFormField(forms.documents, who + '_' + field, parsed[field], context === 'documents')) docChanged.push(fieldName(who + '_' + field));
  const shipment = kind === 'cn' ? {origin_province:parsed.origin}
    : {destination_city:parsed.city, destination_state:parsed.state, destination_zip:parsed.zip};
  if (kind === 'us' && context === 'rates' && parsed.state && !parsed.zip && rateField('destination_zip').value) {
    rateField('destination_zip').value = ''; rateChanged.push(fieldName('destination_zip'));
  }
  // From the documents page the place is filled only when the rate form has none, so a pasted ZIP code
  // never lands next to a different city; otherwise the user is offered a one-click update.
  const placeTaken = context === 'documents' && Object.keys(shipment).some(name => rateField(name).value.trim());
  for (const [name, value] of Object.entries(shipment)) {
    if (value == null) continue;
    if (placeTaken) { if (rateField(name).value.trim() !== String(value)) differs.push([name, value]); continue; }
    if (setFormField(forms.rates, name, value, context === 'rates')) {
      rateChanged.push(fieldName(name));
      if (name === 'destination_state') delete rateField(name).dataset.auto;
    } else if (rateField(name).value.trim() && rateField(name).value.trim() !== String(value)) differs.push([name, value]);
  }
  if (docChanged.length) rememberDraft('documents');
  if (rateChanged.length) { rememberDraft('rates'); renderRateHints(); }
  return {docChanged, rateChanged, differs: differs.length ? Object.fromEntries(Object.entries(shipment).filter(([, value]) => value != null)) : null};
}
async function parsePasted(box) {
  const output = box.querySelector('.paste-result'), text = box.querySelector('textarea').value;
  if (!text.trim()) { output.innerHTML = hint('hint-warn', tr('先把地址整段粘贴到上面的框里。', 'Paste an address into the box first.')); return; }
  let parsed;
  try { parsed = await api('/api/parse-address', {kind:box.dataset.parseKind, text}); }
  catch (error) { output.innerHTML = hint('hint-error', esc(error.message)); return; }
  const result = applyParsedAddress(box.dataset.parseKind, box.dataset.parseContext, parsed);
  const found = [parsed.name, parsed.phone, parsed.email, parsed.address].filter(Boolean).map(esc).join(' · ');
  const filled = [];
  if (result.docChanged.length) filled.push(tr('寄件文件：', 'Documents: ') + result.docChanged.map(esc).join(tr('、', ', ')));
  if (result.rateChanged.length) filled.push(tr('运费页：', 'Rates: ') + result.rateChanged.map(esc).join(tr('、', ', ')));
  let html = '<p class="hint-ok">' + (filled.length ? '✓ ' + tr('已填入：', 'Filled in: ') + (found || '—') : tr('表单里已经是这些内容。', 'Already filled in.')) + '</p>';
  if (parsed.warnings?.length) html += '<ul class="paste-warnings">' + parsed.warnings.map(row => '<li>' + esc(warningText(row)) + '</li>').join('') + '</ul>';
  if (parsed.zip_suggestion && box.dataset.parseContext === 'rates')
    html += '<button type="button" class="text-button" data-zip-suggest="' + esc(parsed.zip_suggestion) + '">' + tr('填入常见邮编 ', 'Use common ZIP ') + esc(parsed.zip_suggestion) + '</button>';
  if (result.differs) {
    const label = box.dataset.parseKind === 'cn' ? result.differs.origin_province
      : [result.differs.destination_city, result.differs.destination_state, result.differs.destination_zip].filter(Boolean).join(', ');
    html += '<p>' + tr('和运费页的地点不同。', 'Differs from the rate form.') +
      ' <button type="button" class="text-button" data-sync-shipment="' + esc(JSON.stringify(result.differs)) + '">' +
      tr('把运费页改成 ', 'Change it to ') + esc(label) + '</button></p>';
  }
  output.innerHTML = html;
}

// On the visible box itself, so the stored kg/cm value is current before the form saves the draft.
measureViews().forEach(view => view.addEventListener('input', () => { rateField(view.dataset.measure).value = toStored(view.dataset.measure, view.value); }));
forms.rates.addEventListener('input', event => {
  const target = event.target;
  if (target.name === 'destination_state') delete target.dataset.auto;
  clearRateError(target);
  if (!target.closest('.paste-box')) renderRateHints();
});
forms.rates.addEventListener('change', event => {
  const name = event.target.name;
  if (name === 'destination_city') settleDestination('city');
  else if (name === 'destination_zip') settleDestination('zip');
  else if (name === 'destination_state') { delete event.target.dataset.auto; settleDestination('state'); }
});
document.addEventListener('click', event => {
  const toggle = event.target.closest('[data-paste-toggle]');
  if (toggle) {
    const box = $('paste-' + toggle.dataset.pasteToggle), open = box.hidden;
    box.hidden = !open; toggle.setAttribute('aria-expanded', String(open));
    if (open) box.querySelector('textarea').focus();
    return;
  }
  const parse = event.target.closest('[data-parse]');
  if (parse) { parsePasted(parse.closest('.paste-box')); return; }
  const suggest = event.target.closest('[data-zip-suggest]');
  if (suggest) {
    rateField('destination_zip').value = suggest.dataset.zipSuggest;
    clearRateError(rateField('destination_zip')); rememberDraft('rates'); settleDestination('zip');
    toast(tr('已填入常见邮编', 'Common ZIP code filled in'));
    return;
  }
  if (event.target.closest('[data-dest-fix]')) { useZipForDestination(); return; }
  const box = event.target.closest('[data-box]');
  if (box) {
    const sizes = box.dataset.box.split(',');
    ['length_cm', 'width_cm', 'height_cm'].forEach((name, index) => { rateField(name).value = sizes[index]; });
    syncMeasureViews(true); clearRateError(forms.rates.querySelector('[data-measure="length_cm"]'));
    measureViews().forEach(clearRateError); rememberDraft('rates'); renderRateHints();
    return;
  }
  const unit = event.target.closest('[data-weight-unit], [data-size-unit]');
  if (unit) {
    if (unit.dataset.weightUnit) { units.weight = unit.dataset.weightUnit; storageSet('parcel-weight-unit', units.weight); }
    else { units.size = unit.dataset.sizeUnit; storageSet('parcel-size-unit', units.size); }
    syncMeasureViews(true); renderRateHints();
    return;
  }
  const direction = event.target.closest('[data-direction]');
  if (direction) { setDirection(direction.dataset.direction); return; }
  const sync = event.target.closest('[data-sync-shipment]');
  if (sync) {
    const values = JSON.parse(sync.dataset.syncShipment);
    for (const [name, value] of Object.entries(values)) rateField(name).value = value;
    if (values.destination_city && !values.destination_zip) rateField('destination_zip').value = '';
    if (values.destination_state) delete rateField('destination_state').dataset.auto;
    rememberDraft('rates'); renderRateHints();
    sync.closest('p').innerHTML = hint('hint-ok', '✓ ' + tr('运费页已更新', 'Rate form updated'));
  }
});
api('/api/regions').then(data => { regions = data; buildPlaceLists(); if (task) renderRateHints(); }).catch(() => {});

async function loadModelSettings() {
  modelSettings = await api('/api/model/settings');
  renderModelSettings();
}
function openModelSettings() {
  $('model-setup').hidden = false;
  $('model-name').focus();
}
$('open-model-settings').onclick = openModelSettings;
$('open-model-settings').hidden = !SETTINGS_MODE;
if (SETTINGS_MODE) addEventListener('load', () => { if ($('assistant-drawer').hidden) document.querySelector('[data-ask]')?.click(); openModelSettings(); });
$('close-model-settings').onclick = () => {
  $('model-setup').hidden = true;
  $('open-model-settings').focus();
};
$('model-settings-form').onsubmit = event => {
  event.preventDefault();
  const error = $('model-settings-error'); error.hidden = true; error.textContent = '';
  const values = Object.fromEntries(new FormData($('model-settings-form')));
  run(tr('正在保存 AI 设置…', 'Saving AI settings…'), async () => {
    try {
      await api('/api/model/settings', values);
      $('model-key').value = '';
      health = await api('/api/health'); await loadModelSettings();
      $('model-setup').hidden = true;
      $('chat-message').focus();
      toast(tr('设置已保存', 'Settings saved'));
    } catch (failure) {
      error.hidden = false; error.textContent = failure.message; throw failure;
    }
  });
};

(async () => {
  try {
    health = await api('/api/health');
    await loadModelSettings();
    const id = storageGet('parcel-task-id'); let restored;
    // The service answered /api/health, so a remembered shipment that fails to load is gone (deleted, or another
    // computer's): start a new one. The error text cannot decide this, since it is translated on the English page.
    if (id) { try { restored = await api('/api/task?id=' + encodeURIComponent(id)); } catch { restored = null; } }
    await switchTo(restored && !restored.is_demo ? restored : await api('/api/tasks', {}));
  } catch (error) { $('messages').innerHTML = '<div class="form-error">' + esc(error.message) + ' <button class="text-button" onclick="location.reload()">' + tr('重新连接', 'Reconnect') + '</button></div>'; toast(error.message, true); }
})();

// One complete, made-up shipment people can keep open beside the form and copy the format from.
const EXAMPLE_SHIPMENTS = {
  cn_us: [
    [['寄件信息', 'Shipment details'], [['寄件方向', 'Direction', ['中国 → 美国', 'China → US']], ['从哪里寄', 'From', ['上海', 'Shanghai']], ['寄到哪里', 'To', 'Boston, MA'],
      ['邮编', 'ZIP', '02110'], ['物品内容', 'Contents', ['衣服、零食', 'Clothes, snacks']], ['包裹重量', 'Weight', '15 kg'], ['包裹尺寸', 'Box size', '50 × 40 × 30 cm']]],
    [['选的渠道', 'Line chosen'], [['渠道', 'Line', ['海运普船敏货（有零食，按敏货）', 'Standard ship, sensitive goods (snacks count as sensitive)']]]],
    [['寄件人（中国）', 'Sender (China)'], [['姓名', 'Name', ['张三', 'Zhang San']], ['电话', 'Phone', '+86 13800000000'], ['地址', 'Address', ['上海市浦东新区示例路 88 号 301 室', 'Room 301, 88 Example Rd, Pudong, Shanghai']]]],
    [['收件人（美国）', 'Recipient (US)'], [['姓名', 'Name', 'Wang Xiaoming'], ['电话', 'Phone', '+1 617-555-0123'], ['地址', 'Address', '1 Main St, Apt 2B, Boston, MA 02110']]],
    [['货品清单', 'Item list'], {head:[['品名', 'Item'], ['数量', 'Qty'], ['单价（美元）', 'Unit price (USD)']], rows:[[['T恤', 'T-shirt'], '5', '8'], [['零食', 'Snacks'], '3', '4']]}],
    [['寄往仓库的国内快递单号', 'Courier number to the warehouse'], [['单号', 'Number', ['SF1234567890123（寄出后才填）', 'SF1234567890123 (added after sending)']]]]
  ],
  us_cn: [
    [['寄件信息', 'Shipment details'], [['寄件方向', 'Direction', ['美国 → 中国', 'US → China']], ['从哪里寄', 'From', 'Los Angeles, CA'], ['寄到哪里', 'To', ['上海', 'Shanghai']],
      ['物品内容', 'Contents', ['旧衣服和书', 'Used clothes and books']], ['包裹重量', 'Weight', '23 kg'], ['包裹尺寸', 'Box size', '60 × 40 × 40 cm']]],
    [['选的渠道', 'Line chosen'], [['渠道', 'Line', ['回国行李·包清关包税', 'Luggage home, customs and duties included']]]],
    [['美国取件人', 'US pickup'], [['姓名', 'Name', 'Li Hua'], ['电话', 'Phone', '+1 213-555-0198'], ['地址', 'Address', '123 Main St, Los Angeles, CA 90012']]],
    [['国内收件人', 'Recipient in China'], [['姓名', 'Name', ['李华', 'Li Hua']], ['电话', 'Phone', '+86 13800000000'], ['地址', 'Address', ['上海市浦东新区示例路 88 号 2 号楼 301 室', 'Room 301, Building 2, 88 Example Rd, Pudong, Shanghai']]]],
    [['货品清单', 'Item list'], {head:[['品名', 'Item'], ['数量', 'Qty'], ['每件价值（元）', 'Value each (CNY)']], rows:[[['旧衣服', 'Used clothes'], '20', '50'], [['书', 'Books'], '10', '30']]}]
  ]
};
let exampleDirection = 'cn_us';
function renderExample() {
  const text = value => esc(Array.isArray(value) ? tr(...value) : value);
  $('example-body').innerHTML = EXAMPLE_SHIPMENTS[exampleDirection].map(([title, content], index) =>
    '<section class="example-section"><h3><span>' + (index + 1) + '</span>' + tr(...title) + '</h3>' + (Array.isArray(content)
      ? '<dl class="example-fields">' + content.map(([zh, en, value]) => '<dt>' + tr(zh, en) + '</dt><dd>' + text(value) + '</dd>').join('') + '</dl>'
      : '<table class="example-table"><thead><tr>' + content.head.map(cell => '<th>' + tr(...cell) + '</th>').join('') + '</tr></thead><tbody>' +
        content.rows.map(row => '<tr>' + row.map(cell => '<td>' + text(cell) + '</td>').join('') + '</tr>').join('') + '</tbody></table>') + '</section>').join('');
  document.querySelectorAll('[data-example-dir]').forEach(tab => tab.setAttribute('aria-selected', String(tab.dataset.exampleDir === exampleDirection)));
}
document.addEventListener('click', event => {
  const open = event.target.closest('[data-example-open]');
  const tab = event.target.closest('[data-example-dir]');
  if (open) {
    event.preventDefault();
    exampleDirection = (rateField('direction').value || task?.fields?.direction) === 'us_cn' ? 'us_cn' : 'cn_us';
    renderExample();
    $('example-panel').hidden = false;
    document.body.classList.add('example-open');
  } else if (tab) {
    exampleDirection = tab.dataset.exampleDir;
    renderExample();
  }
});
$('example-close').onclick = () => { $('example-panel').hidden = true; document.body.classList.remove('example-open'); };

$('continue-card').addEventListener('click', event => {
  const close = event.target.closest('[data-continue-dismiss]');
  if (!close) return;
  storageSet('parcel-continue-dismissed', close.dataset.continueDismiss);
  $('continue-card').hidden = true;
});

// Home page flow: switch between the China → US and US → China steps.
document.querySelectorAll('[data-flow-tab]').forEach(tab => tab.addEventListener('click', () => {
  document.querySelectorAll('[data-flow-tab]').forEach(other => {
    const active = other === tab;
    other.setAttribute('aria-selected', String(active));
    $(other.dataset.flowTab).hidden = !active;
  });
}));

$('inbound-toggle').onclick = () => {
  $('inbound-toggle').setAttribute('aria-expanded', 'true');
  $('inbound-toggle').hidden = true;
  $('inbound-field').hidden = false;
  forms.documents.elements.inbound_tracking.focus();
};

// Home page rates table, from the simulated company's price lists.
function renderPrices() {
  const box = document.getElementById('price-body');
  if (!box || !priceData) return;
  // Prices are set per kg (and per 斤 = 0.5 kg for luggage home); the English page shows pounds.
  const en = language === 'en', LB = 2.20462;
  const lb = kg => String(Math.round(kg * LB * 10) / 10);
  const weight = kg => en ? lb(kg) + ' lb' : kg + ' kg';
  // Chinese lists whole kg (12–20 kg, 21–100 kg); in pounds each band runs to where the next one starts.
  const range = (from, to) => en ? lb(from) + '–' + lb(to + 1) + ' lb' : from + '–' + to + ' kg';
  const over = kg => en ? tr('', 'Over ' + lb(kg - 1) + ' lb') : kg + ' kg 以上';
  const andUp = kg => en ? lb(kg) + ' lb and up' : kg + ' kg 以上';
  const perKg = value => en ? 'CNY ' + (value / LB).toFixed(2) + '/lb' : value + ' 元/kg';
  const perJin = value => en ? 'CNY ' + (value * 2 / LB).toFixed(2) + '/lb' : value + ' 元/斤';
  const days = ([a, b]) => tr(a + '–' + b + ' 天', a + '–' + b + ' days');
  const table = (head, rows) => '<table class="price-table"><thead><tr>' + head.map(cell => '<th scope="col">' + esc(cell) + '</th>').join('') +
    '</tr></thead><tbody>' + rows.map(row => '<tr>' + row.map((cell, i) => i ? '<td>' + esc(cell) + '</td>' : '<th scope="row">' + esc(cell) + '</th>').join('') + '</tr>').join('') + '</tbody></table>';
  let html = '';
  if (priceTab === 'sea') {
    const zones = [['east', '美东', 'US East', '0–3'], ['central', '美中', 'US Central', '4–7'], ['west', '美西', 'US West', '8–9']];
    const tiers = priceData.sea[0].tiers, min = tiers[0].from_kg;
    const tierLabel = i => i < tiers.length - 1 ? range(tiers[i].from_kg, tiers[i + 1].from_kg - 1) : andUp(tiers[i].from_kg);
    html = '<div class="price-zones" role="group" aria-label="' + tr('收件地区', 'Delivery region') + '"><span>' + tr('收件地区', 'Delivery region') + '</span>' +
      zones.map(([key, zh, english, digits]) => '<button type="button" data-price-zone="' + key + '" aria-pressed="' + (priceZone === key) + '">' +
        tr(zh, english) + ' <small>' + tr('邮编 ', 'ZIP ') + digits + '</small></button>').join('') + '</div>' +
      '<div class="price-table-wrap">' + table([tr('渠道', 'Service'), ...tiers.map((_, i) => tierLabel(i)), tr('时效', 'Transit')],
        priceData.sea.map(c => [tr(c.zh, c.en), ...c.tiers.map(t => perKg(t[priceZone])), tr('开船后 ', '') + days(c.transit_days) + tr('', ' after sailing')])) + '</div>' +
      '<p class="price-note">' + esc(tr('不足 ' + min + ' kg 按 ' + min + ' kg 收；超长超大每项加 ' + priceData.sea_size_fee + ' 元。',
        'Under ' + weight(min) + ' is charged as ' + weight(min) + '; each oversize limit exceeded adds CNY ' + priceData.sea_size_fee + '.')) + '</p>';
  } else if (priceTab === 'air') {
    // Same table as sea: one row per line, one column per weight band.
    const express = priceData.air.find(c => c.line === 'express'), bands = express.bands;
    const [b0, b1] = [bands[0].up_to_kg, bands[1].up_to_kg], last = bands[bands.length - 1];
    const heads = [tr(b0 + ' kg 以内', 'Up to ' + weight(b0)), en ? lb(b0) + '–' + lb(b1) + ' lb' : (b0 + 1) + '–' + b1 + ' kg', over(b1 + 1)];
    const rows = priceData.air.map(c => c.line === 'express'
      ? [tr(c.zh, c.en), perKg(c.bands[0].per_kg), perKg(c.bands[1].per_kg),
         perKg(c.bands[c.bands.length - 1].per_kg) + tr(' + ' + last.per_shipment + ' 元/票', ' + CNY ' + last.per_shipment + '/shipment'), days(c.transit_days)]
      : [tr(c.zh, c.en), tr('首 0.5 kg ' + c.first_half_kg + ' 元，续 0.5 kg ' + c.extra_half_kg + ' 元', 'CNY ' + c.first_half_kg + ' first 1.1 lb, CNY ' + c.extra_half_kg + ' each extra 1.1 lb'),
         perKg(c.bulk_per_kg), perKg(c.bulk_per_kg), days(c.transit_days)]);
    const line = priceData.air.find(c => c.line === 'dedicated');
    html = '<div class="price-table-wrap">' + table([tr('渠道', 'Service'), ...heads, tr('时效', 'Transit')], rows) + '</div>' +
      '<p class="price-note">' + esc(tr('空运快递 ' + express.min_kg + ' kg 起寄、包税，' + (b1 + 1) + ' kg 以上不足 ' + last.min_charged_kg + ' kg 按 ' + last.min_charged_kg + ' kg 收；空派专线 ' + line.min_kg + ' kg 起寄。',
        'Air express from ' + weight(express.min_kg) + ', duties included; over ' + weight(b1) + ' at least ' + weight(last.min_charged_kg) + ' is charged. Air dedicated line from ' + weight(line.min_kg) + '.')) + '</p>';
  } else {
    const [own, paid] = priceData.home, t = own.tiers;
    const heads = [tr((t[1].from_kg - 1) + ' kg 以内', 'Under ' + weight(t[1].from_kg)), range(t[1].from_kg, t[2].from_kg - 1), andUp(t[2].from_kg)];
    const when = tr('1–3 天到海关，清关约 10 天', '1–3 days to customs, ~10 days to clear');
    const rows = [
      [tr(own.zh, own.en), tr('首斤 ' + t[0].first_jin + ' 元，续斤 ' + t[0].per_jin + ' 元', 'CNY ' + t[0].first_jin + ' first 1.1 lb, then ' + perJin(t[0].per_jin)), perJin(t[1].per_jin), perJin(t[2].per_jin), when],
      [tr(paid.zh, paid.en), tr(paid.min_kg + ' kg 起寄', 'From ' + weight(paid.min_kg)), perJin(paid.tiers[0].per_jin), perJin(paid.tiers[0].per_jin), when]];
    html = '<div class="price-table-wrap">' + table([tr('渠道', 'Service'), ...heads, tr('时效', 'Transit')], rows) + '</div>' +
      '<p class="price-note">' + esc(tr('1 斤 = 0.5 kg；自己清关另收清关费 ' + own.clearance_fee + ' 元；单箱超长超重每项加 ' + priceData.home_box_fee + ' 元。',
        'Charged in 1.1 lb (0.5 kg) steps; clearing customs yourself adds a CNY ' + own.clearance_fee + ' fee; each box over a size or weight limit adds CNY ' + priceData.home_box_fee + '.')) + '</p>';
  }
  box.innerHTML = html;
  renderCalc();
}
// Price calculator under the rates table: weight and box size in, every line's price out (kg/cm, or lb/in in English).
const LB_PER_KG = 2.20462, CM_PER_IN = 2.54;
// Read the boxes by name: form.elements.length is the number of fields, not the "length" box.
const calcInput = name => document.querySelector('#calc-form [name="' + name + '"]');
function renderCalc() {
  const en = language === 'en', form = document.getElementById('calc-form');
  if (!form) return;
  // Switching language converts what is already typed, so the numbers keep meaning the same parcel.
  if (calcLanguage && calcLanguage !== language) {
    const toEn = language === 'en', round = value => String(Math.round(value * 10) / 10);
    const w = calcInput('weight');
    if (w.value) w.value = round(toEn ? w.value * LB_PER_KG : w.value / LB_PER_KG);
    for (const name of ['length', 'width', 'height']) { const input = calcInput(name); if (input.value) input.value = round(toEn ? input.value / CM_PER_IN : input.value * CM_PER_IN); }
  }
  calcLanguage = language;
  all('[data-calc-unit]').forEach(unit => { unit.textContent = unit.dataset.calcUnit === 'weight' ? tr('kg', 'lb') : tr('cm', 'in'); });
  const home = priceTab === 'home';
  $('calc-goods').hidden = home;
  all('[data-calc-goods]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.calcGoods === calcGoods)));
  const box = $('calc-result');
  if (!calcResult || calcResult.home !== home) { box.innerHTML = ''; $('calc-start').hidden = true; return; }
  const {data, actual} = calcResult;
  const weight = kg => en ? Math.round(kg * LB_PER_KG * 10) / 10 + ' lb' : kgText(kg) + ' kg';
  const yuan = value => '¥' + money(value);
  const days = ([a, b]) => tr(a + '–' + b + ' 天', a + '–' + b + ' days');
  let rows = [], unavailable = [], notes = [], volume = '';
  if (home) {
    const h = data.home;
    if (h.status !== 'estimated') notes.push(tr(h.message || '这箱东西没法估价。', 'This box cannot be priced.'));
    else {
      volume = weight(h.volume_kg) + tr('（长×宽×高÷5000）', ' (L×W×H ÷ 5000)');
      rows = h.options.map(o => ({name:tr(o.zh, o.en), charged:h.billable_kg, when:tr('1–3 天到海关，清关约 10 天', '1–3 days to customs, ~10 days to clear'), total:o.total, eta:etaText(o.eta_from, o.eta_to),
        extra:o.clearance_fee ? tr('含清关费 ' + o.clearance_fee + ' 元、保险 ' + o.insurance + ' 元', 'incl. CNY ' + o.clearance_fee + ' clearance and CNY ' + o.insurance + ' insurance')
          : tr('含保险 ' + o.insurance + ' 元，包清关包税', 'incl. CNY ' + o.insurance + ' insurance; customs and duties included')}));
      for (const s of h.surcharges || []) notes.push(tr(s.zh, s.en) + ' +¥' + s.amount);
    }
  } else {
    const {sea, air} = data;
    if (sea.status === 'estimated') {
      volume = weight(sea.volume_kg) + tr('（海运按长×宽×高÷6000）', ' (sea: L×W×H ÷ 6000)');
      rows.push(...sea.options.map(o => ({name:tr(o.zh, o.en), charged:sea.charged_kg, when:tr('开船后 ', '') + days(o.transit_days) + tr('', ' after sailing'), total:o.total, eta:etaText(o.eta_from, o.eta_to),
        extra:sea.charged_kg > sea.billable_kg ? tr('不足 12 kg 按 12 kg 收', 'charged at least ' + weight(12)) : ''})));
      for (const s of sea.surcharges || []) notes.push(tr('海运', 'Sea: ') + tr(s.zh, s.en) + ' +¥' + s.amount);
    } else if (sea.message) notes.push(tr(sea.message, 'Sea freight cannot take this box.'));
    if (air.status === 'estimated') {
      rows.push(...air.options.map(o => ({name:tr(o.zh, o.en), charged:o.charged_kg, when:days(o.transit_days), total:o.total, eta:etaText(o.eta_from, o.eta_to), extra:o.duties_included ? tr('包税', 'duties included') : ''})));
      unavailable = (air.unavailable || []).map(u => ({name:tr(u.zh, u.en), reason:tr(u.reason_zh, u.reason_en)}));
    }
  }
  rows.sort((a, b) => a.total - b.total);
  const table = rows.length || unavailable.length ? '<table class="calc-table"><thead><tr><th scope="col">' + tr('渠道', 'Line') + '</th><th scope="col">' + tr('计费重量', 'Charged weight') +
    '</th><th scope="col">' + tr('时效', 'Transit') + '</th><th scope="col">' + tr('运费', 'Price') + '</th></tr></thead><tbody>' +
    rows.map((row, index) => '<tr><td>' + esc(row.name) + (index === 0 && rows.length > 1 ? '<span class="calc-best">' + tr('最便宜', 'Cheapest') + '</span>' : '') +
      (row.extra ? '<small>' + esc(row.extra) + '</small>' : '') + '</td><td>' + weight(row.charged) + '</td><td>' + esc(row.when) + (row.eta ? '<small>' + esc(row.eta) + '</small>' : '') + '</td><td>' + yuan(row.total) + '</td></tr>').join('') +
    unavailable.map(row => '<tr class="unavailable"><td>' + esc(row.name) + '</td><td colspan="2">' + esc(row.reason) + '</td><td>—</td></tr>').join('') + '</tbody></table>' : '';
  box.innerHTML = '<p class="calc-summary">' + tr('实际重量 ', 'Actual weight ') + weight(actual) + (volume ? ' · ' + tr('体积重 ', 'volume weight ') + volume : '') +
    tr('。每条线取较大的那个计费。', '. Each line charges the higher of the two.') + '</p>' + table +
    notes.map(note => '<p class="calc-summary">' + esc(note) + '</p>').join('') +
    '<p class="calc-summary">' + tr('这是估算，最终按仓库称重多退少补。', 'This is an estimate; the final charge follows the warehouse weighing.') + '</p>';
  $('calc-start').hidden = !rows.length;
}
async function runCalc() {
  const form = $('calc-form'), en = language === 'en';
  const values = ['weight', 'length', 'width', 'height'].map(name => Number(calcInput(name).value));
  formError('calc', values.every(value => value > 0) ? '' : tr('请填写重量和长、宽、高。', 'Enter the weight, length, width and height.'));
  if (!values.every(value => value > 0)) return;
  const [w, l, wd, h] = values, cm = value => Math.round((en ? value * CM_PER_IN : value) * 10) / 10;
  const kg = Math.round((en ? w / LB_PER_KG : w) * 1000) / 1000;
  try {
    const data = await api('/api/estimate', {direction:priceTab === 'home' ? 'us_cn' : 'cn_us', zone:priceZone, goods_kind:calcGoods,
      weight_kg:kg, length_cm:cm(l), width_cm:cm(wd), height_cm:cm(h)});
    calcResult = {data, actual:kg, home:priceTab === 'home'};
    renderCalc();
  } catch (error) { formError('calc', language === 'en' && /[\u4e00-\u9fff]/.test(error.message) ? 'Could not calculate. Check the numbers and try again.' : error.message); }
}
$('calc-form').addEventListener('submit', event => { event.preventDefault(); runCalc(); });
$('calc-goods').addEventListener('click', event => {
  const button = event.target.closest('[data-calc-goods]'); if (!button) return;
  calcGoods = button.dataset.calcGoods;
  if (calcResult && !calcResult.home) runCalc(); else renderCalc();
});
document.querySelectorAll('[data-price-tab]').forEach(tab => tab.addEventListener('click', () => {
  priceTab = tab.dataset.priceTab;
  document.querySelectorAll('[data-price-tab]').forEach(other => other.setAttribute('aria-selected', String(other === tab)));
  renderPrices();
}));
$('price-body').addEventListener('click', event => {
  const zone = event.target.closest('[data-price-zone]');
  if (zone) { priceZone = zone.dataset.priceZone; renderPrices(); if (calcResult && !calcResult.home) runCalc(); }
});
// Home page buttons that scroll down to "怎么寄" or the rates table.
function scrollToSection(id) {
  requestAnimationFrame(() => $(id).scrollIntoView({behavior:reducedMotion.matches ? 'auto' : 'smooth', block:'start'}));
}
for (const link of all('[data-scroll-to]')) {
  link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    scrollToSection(link.dataset.scrollTo);
  });
}
if (location.hash === '#how') scrollToSection('how');
api('/api/prices').then(data => {
  priceData = data; renderPrices();
  if (location.hash === '#prices') scrollToSection('prices');
}).catch(() => {
  $('price-body').innerHTML = '<p class="price-note">' + tr('运费表暂时打不开，请重启本地服务后刷新。', 'Rates could not be loaded. Restart the local server and refresh.') + '</p>';
});

// Home page: the "how it works" section rises in piece by piece as it scrolls into view.
if ('IntersectionObserver' in window && !reducedMotion.matches) {
  const groups = [
    ['#flow-title, .landing-flow .flow-tabs', 80],
    ['.flow-steps .flow-step', 110],
    ['.flow-journey', 0],
    ['.journey-track li', 120],
    ['.landing-flow .flow-cta', 0],
    ['#prices-title, .landing-prices .flow-tabs', 80],
    ['.price-body', 0]
  ];
  // Each time a piece scrolls in from below it rises again; once it has gone back below the screen it is reset,
  // so scrolling down a second time plays the animation again (pieces scrolled past upwards stay as they are).
  const revealer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) entry.target.classList.add('revealed');
      else if (entry.boundingClientRect.top > 0) entry.target.classList.remove('revealed');
    }
  }, {threshold: .15, rootMargin: '0px 0px -8% 0px'});
  for (const [selector, step] of groups) {
    const parents = new Map();
    for (const element of all(selector)) {
      // Stagger within each list (each direction's steps count from 0 again).
      const index = parents.get(element.parentElement) || 0;
      parents.set(element.parentElement, index + 1);
      element.dataset.reveal = '';
      element.style.setProperty('--reveal-delay', (index * step) + 'ms');
      revealer.observe(element);
    }
  }
  document.documentElement.classList.add('reveal-ready');
}

// Server messages are written in Chinese; in English the page says the same thing itself.
const ERRORS_EN = {
  '请选择有效的运输服务。': 'Choose a valid service.',
  '请先保存包裹需求并计算参考费用，再选择方案。': 'Save the parcel details and compare rates before choosing.',
  '请先保存包裹信息、看到运费，再选渠道。': 'Save the parcel details and compare rates before choosing a line.',
  '该方案不在当前估算中，请重新计算。': 'That option is not in the current rates; compare again.',
  '这个渠道不在当前报价里，请重新比较。': 'That line is not in the current rates; compare again.',
  '美国邮编应为 5 位，可附加 4 位扩展码。': 'A US ZIP code has 5 digits, optionally plus 4.',
  '运单号格式无效。': 'That tracking number does not look right.',
  '请选择付款方式。': 'Choose a payment method.',
  '请输入 1–6000 字的问题。': 'Type a question of 1–6,000 characters.',
  '请先选一个渠道。': 'Choose a line first.',
  '收件人和货品填好、检查通过后才能付款。': 'You can pay once the recipient and items are filled in and checked.',
  '已经预付过了。': 'This shipment is already prepaid.',
  '现在没有需要补的差价。': 'There is no difference to pay.',
  '日期应为 YYYY-MM-DD。': 'Dates use the form YYYY-MM-DD.',
  '文本字段过长或格式错误。': 'A text field is too long or not valid.',
  '最多支持 100 行货品。': 'Up to 100 item lines.',
  '尚未取得物流事件。': 'No tracking events yet.',
  '暂时查不到物流信息，请稍后再试。': 'Tracking isn\'t available right now; please try again later.',
  '请在“追踪”页查询这个单号。': 'Look up this number on the Track page.',
  '现有明细含同名货品，请先合并后再导入 CSV。': 'Some items share a name; merge them before importing the CSV.',
  '发票 CSV 缺少 unit_price 列。': 'The invoice CSV needs a unit_price column.',
  'CSV 需要 description、quantity 列；发票还需要 unit_price 列。': 'The CSV needs description and quantity columns, and unit_price for an invoice.',
  'CSV 需要 1–100 行货品。': 'The CSV needs 1–100 item lines.',
  '运输任务不存在。': 'That shipment no longer exists.',
  '本地服务处理失败，请检查配置和输入。': 'The local service could not finish this; check the settings and what you entered.',
  '任务已在其他请求中更新，请刷新后重试。': 'This shipment was updated elsewhere; reload and try again.'
};
function errorText(message) {
  if (language !== 'en' || !message || !/[一-鿿]/.test(message)) return message;
  if (ERRORS_EN[message]) return ERRORS_EN[message];
  if (message.includes('寄到哪里')) return 'The city, state and ZIP code do not match; fix them under Ship to.';
  if (message.includes('从哪里寄')) return 'The city, state and ZIP code do not match; fix them under Ship from.';
  const line = message.match(/^第 ?(\d+) ?行/);
  if (line) return 'Line ' + line[1] + ': check the quantity and price.';
  if (/有效数字|大于零|小于零|超出支持范围/.test(message)) return 'Check the numbers you entered.';
  return 'That did not go through. Please check what you entered and try again.';
}
// Document-check problems, by their code, in English.
function issueText(issue) {
  if (language !== 'en') return issue.message;
  if (issue.message_en) return issue.message_en;
  const line = issue.item_index != null ? 'Line ' + (issue.item_index + 1) + ': ' : '';
  const code = issue.code || '';
  if (code === 'chinese_us_party') return 'The US side\'s name and address must be in English letters, e.g. Wang Xiaoming.';
  if (code === 'missing_street') return 'Add the house number and street at the front, e.g. 1 Main St, Boston, MA 02110.';
  if (code === 'zip_mismatch') { const zips = issue.message.match(/\d{5}/g) || []; return 'The address ZIP code ' + (zips[0] || '') + ' differs from the ZIP used for the price, ' + (zips[1] || '') + '; please check.'; }
  if (code === 'missing_items') return 'Add the item list.';
  if (code === 'invalid_email') return 'The ' + String(fieldName(issue.field) || 'email').toLowerCase() + ' doesn\'t look right; write it like name@example.com.';
  if (code === 'missing_description') return line + 'say what the item is.';
  if (code === 'vague_description') return line + 'too vague; say what it is, e.g. T-shirt or snacks.';
  if (code === 'refused_item') return line + 'this cannot go home; customs destroys the whole shipment if found. Take it out.';
  if (code === 'non_english_description') return line + 'write the description in English.';
  if (code === 'zero_value') return line + 'the unit price is zero; enter its value.';
  if (code === 'quantity_mismatch') return line + 'the invoice and packed quantities differ.';
  if (code === 'invalid_total_precision') return 'The invoice total takes at most two decimals.';
  if (code === 'total_mismatch') return 'The invoice total does not match the item lines.';
  if (code === 'invalid_item') return line + 'check the quantity and price.';
  if (code.startsWith('missing_')) {
    const name = String(fieldName(issue.field || code.slice(8)) || code.slice(8)).toLowerCase();
    return line ? line + 'add the ' + name + '.' : 'Add the ' + name + '.';
  }
  return issue.message;
}
// Unfinished steps on the checklist, in the page's language.
function stepText(step, home) {
  if (language !== 'en') return step.description;
  return {details:'Fill in the parcel details and compare rates', service:'Choose a line',
    documents: home ? 'Fill in the pickup address, the recipient in China and the items' : 'Fill in the sender, the US recipient and the items'}[step.id] || step.description;
}

// Saved senders and recipients: kept in this browser after a successful save, one click fills a card again.
const SAVED_KEY = 'parcel-saved-parties';
function savedParties() { try { return JSON.parse(storageGet(SAVED_KEY) || '{}') || {}; } catch { return {}; } }
const partyKind = who => $('paste-doc-' + who).dataset.parseKind;  // 'cn' or 'us'
function rememberParties() {
  const saved = savedParties();
  for (const who of ['sender', 'recipient']) {
    const card = document.querySelector('[data-saved-for="' + who + '"]').closest('.party-card');
    if (!card || !card.offsetParent) continue;
    const value = name => String(forms.documents.elements[who + '_' + name].value || '').trim();
    const party = {name:value('name'), phone:value('phone'), email:value('email'), address:value('address')};
    if (!party.name || !party.address) continue;
    if ((task.checks?.issues || []).some(issue => String(issue.field || '').startsWith(who + '_'))) continue;  // only details that passed the check
    const kind = partyKind(who);
    saved[kind] = [party, ...(saved[kind] || []).filter(old => !(old.name === party.name && old.address === party.address))].slice(0, 4);
  }
  storageSet(SAVED_KEY, JSON.stringify(saved));
  renderSavedParties();
}
function renderSavedParties() {
  const saved = savedParties();
  for (const box of document.querySelectorAll('[data-saved-for]')) {
    const list = saved[partyKind(box.dataset.savedFor)] || [];
    box.hidden = !list.length;
    box.innerHTML = '<span class="saved-label">' + tr('常用：', 'Saved: ') + '</span>' + list.map((party, index) =>
      '<span class="saved-chip"><button type="button" class="saved-fill" data-saved-index="' + index + '" title="' + esc(party.address) + '">' +
      esc(party.name) + '<small>' + esc(party.address.split(/[,，]/)[0]) + '</small></button>' +
      '<button type="button" class="saved-remove" data-saved-remove="' + index + '" aria-label="' + esc(tr('删除 ' + party.name, 'Remove ' + party.name)) + '">×</button></span>').join('');
  }
}
document.addEventListener('click', event => {
  const fill = event.target.closest('.saved-fill'), remove = event.target.closest('.saved-remove');
  if (!fill && !remove) return;
  const who = event.target.closest('[data-saved-for]').dataset.savedFor, kind = partyKind(who);
  const saved = savedParties(), list = saved[kind] || [];
  if (remove) {
    list.splice(Number(remove.dataset.savedRemove), 1); saved[kind] = list;
    storageSet(SAVED_KEY, JSON.stringify(saved)); renderSavedParties(); return;
  }
  const party = list[Number(fill.dataset.savedIndex)]; if (!party) return;
  for (const name of ['name', 'phone', 'email', 'address']) forms.documents.elements[who + '_' + name].value = party[name] || '';
  syncPhoneViews();
  forms.documents.elements[who + '_name'].dispatchEvent(new Event('input', {bubbles:true}));
  toast(tr('已填入 ' + party.name, 'Filled in ' + party.name));
});
