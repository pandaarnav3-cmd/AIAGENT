/* Pilot frontend. Talks to the Flask API at API_BASE.
 * Expected endpoints (JSON, Bearer-token auth):
 *  POST /api/auth/register {name,email,password} -> {token,user:{name,email}}
 *  POST /api/auth/login    {email,password}      -> {token,user}
 *  GET  /api/auth/me                             -> {user}
 *  GET  /api/chats                               -> {chats:[{id,title}]}
 *  GET  /api/chats/:id                           -> {id,title,messages:[{role,content}]}
 *  DELETE /api/chats/:id
 *  POST /api/chat {chat_id|null,message,mode}    -> {chat_id,title,reply,provider}
 */
const API_BASE = ''; // same origin when Flask serves this folder
const $ = id => document.getElementById(id);
const emptyEl = $('empty');
const S = { token: localStorage.getItem('pilot_token'), chatId: null, busy: false, signup: false };

async function api(path, method = 'GET', body) {
  const res = await fetch(API_BASE + path, {
    method,
    headers: { 'Content-Type': 'application/json', ...(S.token && { Authorization: 'Bearer ' + S.token }) },
    body: body && JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && S.token) { logout(); throw new Error('Session expired. Please sign in again.'); }
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

/* ---------- Auth ---------- */
function showAuth() { $('app').hidden = true; $('auth').hidden = false; }
function showApp(user) {
  $('auth').hidden = true; $('app').hidden = false;
  $('userName').textContent = user.name || user.email;
  loadChats(); newChat();
}
function logout() { localStorage.removeItem('pilot_token'); S.token = null; showAuth(); }

function setSignup(on) {
  S.signup = on;
  $('aName').hidden = !on; $('aName').required = on;
  $('authBtn').textContent = on ? 'Create account' : 'Sign in';
  $('authSwitch').textContent = on ? 'I already have an account' : 'Create an account';
  $('authSub').textContent = on ? 'Create an account to save your chats.' : 'Sign in to continue your conversations.';
  $('aPass').autocomplete = on ? 'new-password' : 'current-password';
  $('authErr').textContent = '';
}
$('authSwitch').onclick = () => setSignup(!S.signup);
$('authForm').onsubmit = async e => {
  e.preventDefault(); $('authErr').textContent = ''; $('authBtn').disabled = true;
  try {
    const payload = { email: $('aEmail').value.trim(), password: $('aPass').value };
    if (S.signup) payload.name = $('aName').value.trim();
    const d = await api(S.signup ? '/api/auth/register' : '/api/auth/login', 'POST', payload);
    S.token = d.token; localStorage.setItem('pilot_token', d.token);
    $('aPass').value = ''; showApp(d.user);
  } catch (err) { $('authErr').textContent = err.message; }
  $('authBtn').disabled = false;
};
$('logout').onclick = logout;

/* ---------- Chat list ---------- */
async function loadChats() {
  try {
    const { chats } = await api('/api/chats');
    const list = $('chatList'); list.innerHTML = '';
    chats.forEach(c => {
      const row = document.createElement('div');
      row.className = 'chat-item' + (c.id === S.chatId ? ' active' : '');
      const t = document.createElement('button'); t.className = 't'; t.textContent = c.title || 'Untitled';
      t.onclick = () => openChat(c.id);
      const d = document.createElement('button'); d.className = 'd'; d.textContent = '✕';
      d.setAttribute('aria-label', 'Delete chat'); d.onclick = () => removeChat(c.id);
      row.append(t, d); list.append(row);
    });
  } catch (e) { /* list is non-critical */ }
}
async function openChat(id) {
  closeSidebar();
  try {
    const d = await api('/api/chats/' + id);
    S.chatId = d.id; $('chatTitle').textContent = d.title;
    $('messages').innerHTML = '';
    d.messages.forEach(m => addMessage(m.role, m.content));
    scrollDown(); loadChats();
  } catch (e) { alert(e.message); }
}
async function removeChat(id) {
  if (!confirm('Delete this chat?')) return;
  try { await api('/api/chats/' + id, 'DELETE'); if (id === S.chatId) newChat(); loadChats(); }
  catch (e) { alert(e.message); }
}
function newChat() {
  S.chatId = null; $('chatTitle').textContent = 'New chat';
  $('messages').replaceChildren(emptyEl); emptyEl.hidden = false;
  closeSidebar(); $('input').focus(); loadChats();
}
$('newChat').onclick = newChat;

/* ---------- Rendering ---------- */
marked.setOptions({ breaks: true });
function render(md) {
  const wrap = document.createElement('div');
  wrap.innerHTML = DOMPurify.sanitize(marked.parse(md));
  wrap.querySelectorAll('pre').forEach(pre => {
    const code = pre.querySelector('code');
    if (code) hljs.highlightElement(code);
    const b = document.createElement('button'); b.className = 'copy'; b.textContent = 'Copy';
    b.onclick = async () => {
      await navigator.clipboard.writeText(pre.innerText.replace(/Copy$/, '').trim());
      b.textContent = 'Copied'; setTimeout(() => (b.textContent = 'Copy'), 1500);
    };
    pre.append(b);
  });
  return wrap;
}
function addMessage(role, text) {
  emptyEl.hidden = true;
  if (emptyEl.parentNode === $('messages')) $('messages').removeChild(emptyEl);
  const m = document.createElement('article'); m.className = 'msg ' + role;
  const who = document.createElement('div'); who.className = 'who'; who.textContent = role === 'user' ? 'You' : 'Pilot';
  const body = document.createElement('div'); body.className = 'body';
  if (role === 'user') body.textContent = text;
  else if (text) body.append(render(text));
  m.append(who, body); $('messages').append(m); scrollDown(); return body;
}
function scrollDown() { const el = $('messages'); el.scrollTop = el.scrollHeight; }

/* ---------- Sending ---------- */
async function send(text) {
  text = (text || $('input').value).trim();
  if (!text || S.busy) return;
  S.busy = true; $('send').disabled = true;
  $('input').value = ''; autosize();
  addMessage('user', text);
  const pending = addMessage('assistant', '');
  pending.innerHTML = '<span class="dots"><span></span><span></span><span></span></span>';
  try {
    const d = await api('/api/chat', 'POST', { chat_id: S.chatId, message: text, mode: $('mode').value });
    const firstTurn = !S.chatId;
    S.chatId = d.chat_id;
    pending.replaceChildren(render(d.reply)); scrollDown();
    if (d.title) $('chatTitle').textContent = d.title;
    if (d.provider) $('provider').textContent = `Answered by ${d.provider} · Enter to send`;
    if (firstTurn) loadChats();
  } catch (err) {
    pending.textContent = 'Could not get a reply: ' + err.message + ' Check your connection and send again.';
  } finally {
    S.busy = false; $('send').disabled = false; $('input').focus();
  }
}
$('send').onclick = () => send();
$('input').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
});
function autosize() { const t = $('input'); t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 200) + 'px'; }
$('input').addEventListener('input', autosize);
document.querySelectorAll('.chips button').forEach(b => (b.onclick = () => send(b.dataset.p)));

/* ---------- Mobile sidebar ---------- */
function closeSidebar() { $('sidebar').classList.remove('open'); $('scrim').classList.remove('show'); }
$('menuBtn').onclick = () => { $('sidebar').classList.add('open'); $('scrim').classList.add('show'); };
$('scrim').onclick = closeSidebar;

/* ---------- Boot ---------- */
(async () => {
  if (!S.token) return showAuth();
  try { const d = await api('/api/auth/me'); showApp(d.user); } catch { showAuth(); }
})();
