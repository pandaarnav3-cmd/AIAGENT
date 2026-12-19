/* PANDAOX frontend. Talks to the Flask API at API_BASE.
 * Expected endpoints (JSON, Bearer-token auth):
 *  GET  /api/config                              -> {google_client_id,google_enabled}
 *  POST /api/auth/check-email {email}            -> {exists,has_password,has_google}
 *  POST /api/auth/google {credential}            -> {token,user}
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
const S = {
  token: localStorage.getItem('pilot_token'),
  chatId: null,
  busy: false,
  authStep: 'email', // 'email' | 'login' | 'signup'
  authEmail: '',
  googleClientId: '',
  googleReady: false,
};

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
function setAuthStep(step, email = '') {
  S.authStep = step;
  if (email) {
    S.authEmail = email;
    $('aEmail').value = email;
  }
  $('authErr').textContent = '';

  const isEmail = step === 'email';
  const isLogin = step === 'login';
  const isSignup = step === 'signup';

  $('googleBlock').hidden = !isEmail;
  $('authDivider').hidden = !isEmail;
  $('emailChip').hidden = isEmail;
  $('aEmail').hidden = !isEmail;
  $('aName').hidden = !isSignup;
  $('aPass').hidden = isEmail;
  $('aPass').value = '';
  $('aPass').autocomplete = isSignup ? 'new-password' : 'current-password';
  $('aPass').placeholder = isSignup ? 'Create a password (min 8 characters)' : 'Password';

  if (isEmail) {
    $('authTitle').textContent = 'Log in or sign up';
    $('authSub').hidden = true;
    $('authBtn').textContent = 'Continue';
    $('authSwitch').textContent = 'Create an account';
    $('aEmail').focus();
  } else if (isLogin) {
    $('authTitle').textContent = 'Enter your password';
    $('authSub').textContent = 'Sign in to continue your PANDAOX conversations.';
    $('authSub').hidden = false;
    $('emailChipText').textContent = S.authEmail;
    $('authBtn').textContent = 'Sign in';
    $('authSwitch').textContent = 'Create a new account instead';
    $('aPass').focus();
  } else {
    $('authTitle').textContent = 'Create your account';
    $('authSub').textContent = 'Save your chats and access them anywhere.';
    $('authSub').hidden = false;
    $('emailChipText').textContent = S.authEmail;
    $('authBtn').textContent = 'Create account';
    $('authSwitch').textContent = 'Already have an account? Sign in';
    (S.authEmail ? $('aName') : $('aEmail')).focus();
    if (!S.authEmail) {
      $('emailChip').hidden = true;
      $('aEmail').hidden = false;
    }
  }
}

function showAuth() {
  $('app').hidden = true;
  $('auth').hidden = false;
  setAuthStep('email');
}
function showApp(user) {
  $('auth').hidden = true;
  $('app').hidden = false;
  $('userName').textContent = user.name || user.email;
  loadChats(); newChat();
}
function logout() {
  localStorage.removeItem('pilot_token');
  S.token = null;
  S.authEmail = '';
  $('aEmail').value = '';
  $('aName').value = '';
  $('aPass').value = '';
  showAuth();
}

function finishAuth(data) {
  S.token = data.token;
  localStorage.setItem('pilot_token', data.token);
  $('aPass').value = '';
  showApp(data.user);
}

async function handleGoogleCredential(response) {
  $('authErr').textContent = '';
  try {
    const d = await api('/api/auth/google', 'POST', { credential: response.credential });
    finishAuth(d);
  } catch (err) {
    $('authErr').textContent = err.message;
  }
}

function mountGoogleButton(attempt = 0) {
  if (!S.googleClientId || S.googleReady) return;
  const gsi = window.google && window.google.accounts && window.google.accounts.id;
  if (!gsi) {
    if (attempt < 20) setTimeout(() => mountGoogleButton(attempt + 1), 250);
    return;
  }
  gsi.initialize({
    client_id: S.googleClientId,
    callback: handleGoogleCredential,
    auto_select: false,
  });
  const slot = $('googleRenderSlot');
  slot.innerHTML = '';
  const dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  gsi.renderButton(slot, {
    theme: dark ? 'filled_black' : 'outline',
    size: 'large',
    shape: 'pill',
    text: 'continue_with',
    width: Math.min(360, slot.parentElement.clientWidth || 360),
    logo_alignment: 'center',
  });
  slot.hidden = false;
  $('googleFallbackBtn').hidden = true;
  S.googleReady = true;
}

async function initAuthConfig() {
  try {
    const cfg = await api('/api/config');
    if (cfg.google_enabled && cfg.google_client_id) {
      S.googleClientId = cfg.google_client_id;
      mountGoogleButton();
    }
  } catch {
    // Keep fallback button visible if config request fails
  }
}

$('googleFallbackBtn').onclick = () => {
  $('authErr').textContent = S.googleClientId
    ? 'Google Sign-In is still loading. Please try again in a moment.'
    : 'Google Sign-In is ready — add GOOGLE_CLIENT_ID to .env (and Render Environment Variables) to enable it.';
};

$('emailEditBtn').onclick = () => setAuthStep('email', S.authEmail);
$('authSwitch').onclick = () => {
  const email = $('aEmail').value.trim() || S.authEmail;
  if (S.authStep === 'signup') setAuthStep('email', email);
  else setAuthStep('signup', email);
};

$('authForm').onsubmit = async e => {
  e.preventDefault();
  $('authErr').textContent = '';
  const btn = $('authBtn');
  btn.disabled = true;
  try {
    if (S.authStep === 'email') {
      const email = $('aEmail').value.trim().toLowerCase();
      if (!email || !email.includes('@')) throw new Error('Please enter a valid email address.');
      const res = await api('/api/auth/check-email', 'POST', { email });
      if (res.exists && res.has_password) {
        setAuthStep('login', email);
      } else if (res.exists && res.has_google && !res.has_password) {
        $('authErr').textContent = 'This account uses Google Sign-In. Click Continue with Google above.';
      } else {
        setAuthStep('signup', email);
      }
    } else if (S.authStep === 'login') {
      const email = (S.authEmail || $('aEmail').value).trim().toLowerCase();
      const password = $('aPass').value;
      if (!password) throw new Error('Please enter your password.');
      const d = await api('/api/auth/login', 'POST', { email, password });
      finishAuth(d);
    } else {
      const email = ($('aEmail').hidden ? S.authEmail : $('aEmail').value).trim().toLowerCase();
      const name = $('aName').value.trim();
      const password = $('aPass').value;
      if (!email || !email.includes('@')) throw new Error('Please enter a valid email address.');
      if (!name) throw new Error('Please enter your name.');
      if (password.length < 8) throw new Error('Password must be at least 8 characters.');
      const d = await api('/api/auth/register', 'POST', { name, email, password });
      finishAuth(d);
    }
  } catch (err) {
    $('authErr').textContent = err.message;
  } finally {
    btn.disabled = false;
  }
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
  const who = document.createElement('div'); who.className = 'who';
  if (role === 'user') {
    who.textContent = 'You';
  } else {
    const logo = document.createElement('img');
    logo.src = 'assets/pandaox-logo.jpg';
    logo.alt = 'PANDAOX';
    logo.className = 'who-logo';
    who.append(logo, 'PANDAOX');
  }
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
  initAuthConfig();
  if (!S.token) return showAuth();
  try { const d = await api('/api/auth/me'); showApp(d.user); } catch { showAuth(); }
})();
