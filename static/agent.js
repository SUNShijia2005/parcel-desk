'use strict';
// Staff console: lists chats where a customer asked for a person, and lets an agent reply.
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let conversations = [], selected = null, lastRenderKey = '', sending = false;

function storedName() { try { return localStorage.getItem('parcel-agent-name') || ''; } catch { return ''; } }
$('agent-name').value = storedName() || '客服';
$('agent-name').addEventListener('input', () => { try { localStorage.setItem('parcel-agent-name', $('agent-name').value.trim()); } catch {} });

async function api(path, body) {
  const response = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || '请求没有完成，请稍后再试。');
  return data;
}
function time(value) {
  if (!value) return '';
  const date = new Date(value), minutes = Math.round((Date.now() - date) / 60000);
  if (minutes < 1) return '刚刚';
  if (minutes < 60) return minutes + ' 分钟前';
  return date.toLocaleString('zh-CN', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'});
}
const statusName = {waiting:'等待接入', active:'进行中', closed:'已结束'};

function renderList() {
  const order = {waiting:0, active:1, closed:2};
  const rows = [...conversations].sort((a, b) => (order[a.status] - order[b.status]) || String(b.updated_at).localeCompare(String(a.updated_at)));
  const waiting = rows.filter(row => row.status === 'waiting' || (row.status === 'active' && row.last_role === 'user')).length;
  document.title = (waiting ? '(' + waiting + ') ' : '') + '客服后台 · Parcel Desk';
  $('conversation-list').innerHTML = rows.length ? rows.map(row =>
    '<button type="button" class="agent-row' + (row.id === selected ? ' selected' : '') + (row.status === 'closed' ? ' closed' : '') + '" data-id="' + esc(row.id) + '">' +
    '<span class="agent-row-top"><span class="agent-badge ' + esc(row.status) + '">' + statusName[row.status] + '</span>' +
    (row.agent_unread ? '<span class="agent-unread">' + row.agent_unread + '</span>' : '') + '<time>' + esc(time(row.updated_at)) + '</time></span>' +
    '<strong>' + esc([row.route, row.goods].filter(Boolean).join(' · ') || '未填寄件信息') + '</strong>' +
    '<span class="agent-last">' + esc((row.last_role === 'agent' ? '你：' : '') + (row.last_text || '')) + '</span></button>').join('')
    : '<p class="agent-empty">还没有客户转人工。客户在 AI 助手里说“转人工”就会出现在这里。</p>';
}
function messageHtml(m) {
  if (m.role === 'system') return '<div class="message system"><span>' + esc(m.text) + '</span></div>';
  if (m.role === 'user') return '<div class="message"><div class="message-body customer"><div class="agent-label">客户</div><div class="message-text">' + esc(m.text) + '</div></div></div>';
  if (m.role === 'agent') return '<div class="message user"><div class="message-body"><div class="agent-label">' + esc(m.agent || '客服') + '</div><div class="message-text">' + esc(m.text) + '</div></div></div>';
  return '<div class="message"><div class="message-body ai"><div class="agent-label">AI 助手</div><div class="message-text">' + esc(m.text) + '</div></div></div>';
}
function renderChat() {
  const row = conversations.find(item => item.id === selected);
  $('agent-compose').hidden = !row || row.status === 'closed';
  if (!row) { $('chat-head').innerHTML = '<p class="agent-empty">在左边选一段对话。</p>'; $('agent-messages').innerHTML = ''; return; }
  const f = row.fields || {};
  const facts = [row.route, f.goods, f.weight_kg ? f.weight_kg + ' kg' : '',
    [f.length_cm, f.width_cm, f.height_cm].every(Boolean) ? [f.length_cm, f.width_cm, f.height_cm].join(' × ') + ' cm' : ''].filter(Boolean);
  $('chat-head').innerHTML = '<div><span class="agent-badge ' + esc(row.status) + '">' + statusName[row.status] + '</span> ' +
    (row.agent ? '<span class="agent-who">接待：' + esc(row.agent) + '</span>' : '') + '</div>' +
    '<p class="agent-facts">' + esc(facts.join(' · ') || '客户还没填寄件信息') + '</p>';
  const key = row.id + ':' + row.messages.length + ':' + row.status;
  if (key === lastRenderKey) return;
  const box = $('agent-messages'), nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80 || !lastRenderKey.startsWith(row.id);
  box.innerHTML = row.messages.map(messageHtml).join('');
  if (nearBottom) box.scrollTop = box.scrollHeight;
  lastRenderKey = key;
}
async function refresh() {
  try {
    conversations = (await api('/api/agent/conversations')).conversations;
    $('agent-online').textContent = '● 在线'; $('agent-online').classList.remove('offline');
    if (!selected) selected = conversations.find(row => row.status === 'waiting')?.id || null;
    renderList(); renderChat();
  } catch {
    $('agent-online').textContent = '● 连接中断'; $('agent-online').classList.add('offline');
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
    const {conversation} = await api('/api/agent/reply', {id:selected, text, agent:$('agent-name').value.trim() || '客服'});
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
refresh();
setInterval(refresh, 3000);
