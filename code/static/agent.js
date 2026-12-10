'use strict';
// Staff console: lists chats where a customer asked for a person, and lets an agent reply.
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let conversations = [], selected = null, lastRenderKey = '', sending = false;
let shipments = [], weighView = false;

// Language: shared with the customer site's switch, so both open in the same language.
const storage = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch {} }
};
let language = storage.get('parcel-language') === 'en' ? 'en' : 'zh';
const tr = (zh, en) => language === 'en' ? en : zh;
const hasChinese = text => /[一-鿿]/.test(text);
const translations = [['[data-en]', 'textContent', 'en'], ['[data-placeholder-en]', 'placeholder', 'placeholderEn'], ['[data-aria-en]', 'aria-label', 'ariaEn']]
  .flatMap(([selector, key, source]) => [...document.querySelectorAll(selector)].map(element => ({
    element, key, en:element.dataset[source], zh:key === 'textContent' ? element.textContent : element.getAttribute(key)
  })));
function applyLanguage() {
  document.documentElement.lang = tr('zh-CN', 'en');
  for (const {element, key, en, zh} of translations) {
    if (key === 'textContent') element.textContent = tr(zh, en);
    else element.setAttribute(key, tr(zh, en));
  }
  $('agent-language').textContent = tr('EN', '中文');
  $('agent-language').lang = tr('en', 'zh-CN');
  $('agent-language').setAttribute('aria-label', tr('Switch to English', '切换到中文'));
  if (['客服', 'Agent', ''].includes($('agent-name').value.trim())) $('agent-name').value = tr('客服', 'Agent');
  $('agent-online').textContent = $('agent-online').classList.contains('offline') ? tr('● 连接中断', '● Disconnected') : tr('● 在线', '● Online');
  lastRenderKey = '';
  renderList(); renderChat(); renderWeigh(true);
}
$('agent-language').onclick = () => {
  language = tr('en', 'zh');
  storage.set('parcel-language', language);
  applyLanguage();
};

$('agent-name').value = storage.get('parcel-agent-name') || tr('客服', 'Agent');
$('agent-name').addEventListener('input', () => storage.set('parcel-agent-name', $('agent-name').value.trim()));

async function api(path, body) {
  const response = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {});
  const data = await response.json().catch(() => ({}));
  // Server messages are written in Chinese; in English a plain message stands in for them.
  if (!response.ok) throw new Error(data.error && !(language === 'en' && hasChinese(data.error)) ? data.error
    : tr('请求没有完成，请检查后再试。', 'That did not go through. Check the values and try again.'));
  return data;
}
function time(value) {
  if (!value) return '';
  const date = new Date(value), minutes = Math.round((Date.now() - date) / 60000);
  if (minutes < 1) return tr('刚刚', 'just now');
  if (minutes < 60) return tr(minutes + ' 分钟前', minutes + ' min ago');
  return date.toLocaleString(tr('zh-CN', 'en-US'), {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'});
}
const statusNames = {waiting:['等待接入', 'Waiting'], active:['进行中', 'Active'], closed:['已结束', 'Ended']};
const statusName = key => tr(...statusNames[key]);

function renderList() {
  const order = {waiting:0, active:1, closed:2};
  const rows = [...conversations].sort((a, b) => (order[a.status] - order[b.status]) || String(b.updated_at).localeCompare(String(a.updated_at)));
  const waiting = rows.filter(row => row.status === 'waiting' || (row.status === 'active' && row.last_role === 'user')).length;
  document.title = (waiting ? '(' + waiting + ') ' : '') + tr('客服后台', 'Staff console') + ' · Parcel Desk';
  $('conversation-list').innerHTML = rows.length ? rows.map(row =>
    '<button type="button" class="agent-row' + (row.id === selected ? ' selected' : '') + (row.status === 'closed' ? ' closed' : '') + '" data-id="' + esc(row.id) + '">' +
    '<span class="agent-row-top"><span class="agent-badge ' + esc(row.status) + '">' + statusName(row.status) + '</span>' +
    (row.agent_unread ? '<span class="agent-unread">' + row.agent_unread + '</span>' : '') + '<time>' + esc(time(row.updated_at)) + '</time></span>' +
    '<strong>' + esc([row.route, row.goods].filter(Boolean).join(' · ') || tr('未填寄件信息', 'No shipment details yet')) + '</strong>' +
    '<span class="agent-last">' + esc((row.last_role === 'agent' ? tr('你：', 'You: ') : '') + (row.last_text || '')) + '</span></button>').join('')
    : '<p class="agent-empty">' + tr('还没有客户转人工。客户在 AI 助手里说“转人工”就会出现在这里。',
      'No customer has asked for a person yet. When one asks for an agent in the AI assistant, the chat appears here.') + '</p>';
}
function messageHtml(m) {
  if (m.role === 'system') return '<div class="message system"><span>' + esc(tr(m.text, m.text_en || m.text)) + '</span></div>';
  if (m.role === 'user') return '<div class="message"><div class="message-body customer"><div class="agent-label">' + tr('客户', 'Customer') + '</div><div class="message-text">' + esc(m.text) + '</div></div></div>';
  if (m.role === 'agent') return '<div class="message user"><div class="message-body"><div class="agent-label">' + esc(m.agent || tr('客服', 'Agent')) + '</div><div class="message-text">' + esc(m.text) + '</div></div></div>';
  return '<div class="message"><div class="message-body ai"><div class="agent-label">' + tr('AI 助手', 'AI assistant') + '</div><div class="message-text">' + esc(m.text) + '</div></div></div>';
}
function renderChat() {
  const row = conversations.find(item => item.id === selected);
  $('agent-compose').hidden = !row || row.status === 'closed';
  if (!row) { $('chat-head').innerHTML = '<p class="agent-empty">' + tr('在左边选一段对话。', 'Pick a chat on the left.') + '</p>'; $('agent-messages').innerHTML = ''; return; }
  const f = row.fields || {};
  const facts = [row.route, f.goods, f.weight_kg ? f.weight_kg + ' kg' : '',
    [f.length_cm, f.width_cm, f.height_cm].every(Boolean) ? [f.length_cm, f.width_cm, f.height_cm].join(' × ') + ' cm' : ''].filter(Boolean);
  $('chat-head').innerHTML = '<div><span class="agent-badge ' + esc(row.status) + '">' + statusName(row.status) + '</span> ' +
    (row.agent ? '<span class="agent-who">' + tr('接待：', 'Handled by ') + esc(row.agent) + '</span>' : '') + '</div>' +
    '<p class="agent-facts">' + esc(facts.join(' · ') || tr('客户还没填寄件信息', 'The customer has not filled in shipment details yet')) + '</p>';
  const key = row.id + ':' + row.messages.length + ':' + row.status + ':' + language;
  if (key === lastRenderKey) return;
  const box = $('agent-messages'), nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80 || !lastRenderKey.startsWith(row.id);
  box.innerHTML = row.messages.map(messageHtml).join('');
  if (nearBottom) box.scrollTop = box.scrollHeight;
  lastRenderKey = key;
}
async function refresh() {
  try {
    conversations = (await api('/api/agent/conversations')).conversations;
    $('agent-online').textContent = tr('● 在线', '● Online'); $('agent-online').classList.remove('offline');
    if (!selected) selected = conversations.find(row => row.status === 'waiting')?.id || null;
    renderList(); renderChat();
  } catch {
    $('agent-online').textContent = tr('● 连接中断', '● Disconnected'); $('agent-online').classList.add('offline');
  }
}
$('conversation-list').addEventListener('click', event => {
  const row = event.target.closest('[data-id]'); if (!row) return;
  selected = row.dataset.id; lastRenderKey = ''; renderList(); renderChat(); $('agent-text').focus();
});
$('agent-form').onsubmit = async event => {
  event.preventDefault();
  const text = $('agent-text').value.trim();
  if (!text || !selected || sending) return;
  sending = true; $('agent-error').textContent = '';
  try {
    const {conversation} = await api('/api/agent/reply', {id:selected, text, agent:$('agent-name').value.trim() || tr('客服', 'Agent')});
    $('agent-text').value = '';
    conversations = conversations.map(row => row.id === conversation.id ? {...row, ...conversation} : row);
    renderList(); renderChat();
  } catch (error) { $('agent-error').textContent = error.message; }
  finally { sending = false; }
};
$('agent-text').onkeydown = event => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); $('agent-form').requestSubmit(); } };
$('agent-close').onclick = async () => {
  if (!selected) return;
  try { await api('/api/agent/close', {id:selected}); await refresh(); }
  catch (error) { $('agent-error').textContent = error.message; }
};

// Warehouse weighing: prepaid shipments wait here for their measured weight and size.
const yuan = value => '¥' + Number(value).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});
const payStatuses = {deposit_paid:['待称重', 'To weigh'], balance_due:['待客户补差价', 'Customer owes the difference'], settled:['已结清', 'Paid in full']};
const payStatus = key => tr(...payStatuses[key]);
function weighRow(row) {
  const p = row.payment, d = row.declared || {}, w = p.weighed;
  const declared = [d.weight_kg && d.weight_kg + ' kg', [d.length_cm, d.width_cm, d.height_cm].every(Boolean) && [d.length_cm, d.width_cm, d.height_cm].join('×') + ' cm'].filter(Boolean);
  // Once it has left, the badge shows where it is rather than the payment.
  const moving = row.timeline && ['departed', 'arrived', 'cleared', 'out_for_delivery', 'delivered'].includes(row.timeline.current)
    ? row.timeline.stages.find(stage => stage.key === row.timeline.current) : null;
  const badge = moving ? tr(moving.zh, moving.en) : payStatus(p.status);
  const head = '<div class="weigh-head"><span class="agent-badge ' + (p.status === 'deposit_paid' ? 'waiting' : p.status === 'settled' ? 'closed' : 'active') + '">' + esc(badge) + '</span>' +
    '<strong>' + esc([row.route, row.goods].filter(Boolean).join(' · ') || tr('寄件', 'Shipment')) + '</strong><time>' + esc(time(row.updated_at)) + '</time></div>' +
    '<p class="agent-facts">' + esc(tr(p.name || p.service, p.name_en || p.name || p.service)) + tr(' · 预付 ', ' · prepaid ') + yuan(p.deposit.amount) +
    tr('（', ' (') + esc(tr(p.deposit.method_zh, p.deposit.method_en)) + tr('）', ')') +
    (row.inbound_tracking ? tr(' · 国内单号 ', ' · domestic courier no. ') + esc(row.inbound_tracking) : '') +
    tr(' · 客户填的：', ' · customer entered: ') + esc(declared.join(tr('，', ', '))) + '</p>';
  if (w) {
    const outcome = p.difference > 0 ? tr('客户要补 ', 'customer pays ') + yuan(p.difference) + (p.balance ? tr('（已补）', ' (paid)') : '')
      : p.difference < 0 ? tr('退回客户 ', 'refund to customer ') + yuan(-p.difference) : tr('和预付一样', 'same as prepaid');
    return '<article class="weigh-row">' + head + '<p class="weigh-result">' + tr('称出 ', 'Weighed ') + w.weight_kg + ' kg' + tr('，', ', ') +
      [w.length_cm, w.width_cm, w.height_cm].join('×') + ' cm' + tr('，计费 ', ', charged ') + w.charged_kg + ' kg' +
      tr('，实际运费 ', ', final charge ') + yuan(w.total) + tr('；', '; ') + outcome + '</p>' + shippingHtml(row) + '</article>';
  }
  const input = (name, label, value, unit) => '<label>' + label + '<span class="weigh-input"><input name="' + name + '" type="number" min="0" step="0.1" value="' + esc(value ?? '') + '" required><small>' + unit + '</small></span></label>';
  return '<article class="weigh-row">' + head + '<form class="weigh-form" data-weigh="' + esc(row.id) + '">' +
    input('weight_kg', tr('实际重量', 'Actual weight'), d.weight_kg, 'kg') + input('length_cm', tr('长', 'Length'), d.length_cm, 'cm') +
    input('width_cm', tr('宽', 'Width'), d.width_cm, 'cm') + input('height_cm', tr('高', 'Height'), d.height_cm, 'cm') +
    '<button class="button primary" type="submit">' + tr('录入称重', 'Save weighing') + '</button><span class="hint-error" role="alert"></span></form></article>';
}
// After weighing: the journey so far, and one button for the next step (only once the payment is settled).
const shortDate = value => new Date(value + 'T00:00:00').toLocaleDateString(tr('zh-CN', 'en-US'), {month:'numeric', day:'numeric'});
function shippingHtml(row) {
  const line = row.timeline;
  if (!line) return '';
  const track = '<ol class="ship-track">' + line.stages.map(stage => '<li class="' + (stage.done ? 'done' : '') + '"><span>' + esc(tr(stage.zh, stage.en)) + '</span><small>' +
    (stage.done ? shortDate(stage.date) : tr('预计 ', 'est. ') + shortDate(stage.from)) + '</small></li>').join('') + '</ol>';
  const next = line.stages.find(stage => stage.key === row.next_stage);
  const action = next ? '<div class="ship-action"><button class="button primary compact" type="button" data-ship="' + esc(row.id) + '" data-stage="' + esc(next.key) + '">' +
      tr('标记：', 'Mark: ') + esc(tr(next.zh, next.en)) + '</button><span class="hint-error" role="alert"></span></div>'
    : line.delivered ? '<p class="ship-note">' + tr('已签收，物流结束。', 'Delivered; the journey is complete.') + '</p>'
    : row.payment.status === 'balance_due' ? '<p class="ship-note">' + tr('客户补完差价后才能发货。', 'Ship once the customer has paid the difference.') + '</p>' : '';
  return track + action;
}
function renderWeigh(force = false) {
  const order = {deposit_paid:0, balance_due:1, settled:2};
  const rows = [...shipments].sort((a, b) => (order[a.payment.status] - order[b.payment.status]) || String(b.updated_at).localeCompare(String(a.updated_at)));
  const waiting = rows.filter(row => row.payment.status === 'deposit_paid').length;
  $('weigh-count').hidden = !waiting; $('weigh-count').textContent = waiting;
  if (!weighView || (!force && document.activeElement?.closest?.('.weigh-form'))) return;  // never redraw under someone typing
  $('weigh-list').innerHTML = rows.length ? rows.map(weighRow).join('') : '<p class="agent-empty">' +
    tr('还没有预付的寄件。客户在准备清单页预付后会出现在这里。', 'No prepaid shipments yet. They appear here once a customer prepays on the checklist page.') + '</p>';
}
async function refreshWeigh() {
  try { shipments = (await api('/api/agent/payments')).shipments; renderWeigh(); } catch {}
}
document.querySelectorAll('[data-agent-tab]').forEach(tab => tab.addEventListener('click', () => {
  weighView = tab.dataset.agentTab === 'weigh';
  document.querySelectorAll('[data-agent-tab]').forEach(other => other.setAttribute('aria-pressed', String(other === tab)));
  $('chat-view').hidden = weighView; $('weigh-view').hidden = !weighView;
  renderWeigh(true);
  refreshWeigh();
}));
$('weigh-list').addEventListener('click', async event => {
  const button = event.target.closest('[data-ship]'); if (!button) return;
  const error = button.parentElement.querySelector('.hint-error'); error.textContent = '';
  button.disabled = true;
  try {
    const {shipment} = await api('/api/agent/ship', {id:button.dataset.ship, stage:button.dataset.stage});
    shipments = shipments.map(row => row.id === shipment.id ? shipment : row);
    renderWeigh(true);
  } catch (failure) { error.textContent = failure.message; button.disabled = false; }
});
$('weigh-list').addEventListener('submit', async event => {
  const form = event.target.closest('[data-weigh]'); if (!form) return;
  event.preventDefault();
  const values = Object.fromEntries([...form.querySelectorAll('input')].map(input => [input.name, Number(input.value)]));
  const error = form.querySelector('.hint-error'); error.textContent = '';
  try {
    const {shipment} = await api('/api/agent/weigh', {id:form.dataset.weigh, ...values});
    shipments = shipments.map(row => row.id === shipment.id ? shipment : row);
    document.activeElement?.blur?.(); renderWeigh();
  } catch (failure) { error.textContent = failure.message; }
});

applyLanguage();
refresh();
setInterval(refresh, 3000);
refreshWeigh();
setInterval(refreshWeigh, 5000);
