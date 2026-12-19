/* PANDAOX frontend. Talks to the Flask API at API_BASE.
 * Zero browser alert()/confirm() dialogs — uses custom in-app modal & toast notifications.
 */
const API_BASE = '';
const $ = id => document.getElementById(id);
const emptyEl = $('empty');
const S = {
  token: localStorage.getItem('pilot_token'),
  user: null,
  chatId: null,
  busy: false,
  view: 'chat', // 'chat' | 'billing' | 'resume' | 'career'
  authStep: 'email', // 'email' | 'login' | 'signup'
  authEmail: '',
  googleClientId: '',
  googleReady: false,
  features: { billing_enabled: true, resume_enabled: true, career_advisor_enabled: true, default_daily_limit: 20 },
  careers: [],
  selectedSkills: new Set(),
  currentResumeMd: '',
  isUnlimited: false,
  dailyLimit: null,
  usedToday: 0,
  chatUserTurns: 0,
  limitLocked: false,
};

/* ---------- Toasts & Custom Modal ---------- */
function toast(message, type = 'info') {
  const stack = $('toastStack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transition = 'opacity .2s ease';
    setTimeout(() => el.remove(), 220);
  }, 3800);
}

function confirmModal({ title, message, confirmText = 'Confirm', cancelText = 'Cancel', danger = false, requireText = '' }) {
  return new Promise(resolve => {
    const overlay = $('modalOverlay');
    const titleEl = $('modalTitle');
    const msgEl = $('modalMessage');
    const inputEl = $('modalInput');
    const okBtn = $('modalConfirm');
    const cancelBtn = $('modalCancel');

    titleEl.textContent = title;
    msgEl.textContent = message;
    okBtn.textContent = confirmText;
    cancelBtn.textContent = cancelText;
    okBtn.className = danger ? 'btn danger' : 'btn primary';
    if (requireText) {
      inputEl.hidden = false;
      inputEl.value = '';
      inputEl.placeholder = `Type ${requireText} to confirm`;
      okBtn.disabled = true;
      inputEl.oninput = () => {
        okBtn.disabled = inputEl.value.trim().toUpperCase() !== requireText.toUpperCase();
      };
    } else {
      inputEl.hidden = true;
      inputEl.oninput = null;
      okBtn.disabled = false;
    }
    overlay.hidden = false;

    const close = result => {
      overlay.hidden = true;
      inputEl.hidden = true;
      inputEl.value = '';
      inputEl.oninput = null;
      okBtn.disabled = false;
      okBtn.onclick = null;
      cancelBtn.onclick = null;
      overlay.onclick = null;
      document.removeEventListener('keydown', onKey);
      resolve(result);
    };
    const onKey = e => { if (e.key === 'Escape') close(false); };
    okBtn.onclick = () => close(true);
    cancelBtn.onclick = () => close(false);
    overlay.onclick = e => { if (e.target === overlay) close(false); };
    document.addEventListener('keydown', onKey);
    (requireText ? inputEl : cancelBtn).focus();
  });
}

/* ---------- API Helper ---------- */
async function api(path, method = 'GET', body) {
  const res = await fetch(API_BASE + path, {
    method,
    headers: { 'Content-Type': 'application/json', ...(S.token && { Authorization: 'Bearer ' + S.token }) },
    body: body && JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && S.token && !path.startsWith('/api/auth/logout')) {
    clearLocalSession(data.error || 'Your session has ended. Please sign in again.');
    throw new Error(data.error || 'Session expired. Please sign in again.');
  }
  if (!res.ok) {
    const err = new Error(data.error || `Request failed (${res.status})`);
    err.status = res.status;
    err.data = data;
    throw err;
  }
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
  S.user = user;
  $('auth').hidden = true;
  $('app').hidden = false;
  $('userName').textContent = user.name || user.email;
  if ($('rName') && !$('rName').value) $('rName').value = user.name || '';
  if ($('rEmail') && !$('rEmail').value) $('rEmail').value = user.email || '';
  loadFeatures().then(() => loadUsage()).then(() => loadChats());
  switchView('chat');
  newChat();
}

function clearLocalSession(message) {
  localStorage.removeItem('pilot_token');
  S.token = null;
  S.user = null;
  S.chatId = null;
  S.chatUserTurns = 0;
  S.isUnlimited = false;
  S.dailyLimit = null;
  S.usedToday = 0;
  S.limitLocked = false;
  S.authEmail = '';
  $('aEmail').value = '';
  $('aName').value = '';
  $('aPass').value = '';
  showAuth();
  if (message) toast(message, 'info');
}

async function logout(askConfirm = true) {
  if (askConfirm) {
    const ok = await confirmModal({
      title: 'Log out of PANDAOX?',
      message: 'Your active session will be signed out on the server and across all open devices.',
      confirmText: 'Log out',
      danger: true,
    });
    if (!ok) return;
  }
  const token = S.token;
  if (token) {
    try {
      await fetch(API_BASE + '/api/auth/logout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      });
    } catch {
      // Proceed clearing client session even if network drops
    }
  }
  clearLocalSession('You have been logged out securely.');
}

function showSplashThenApp(user) {
  const splash = $('splash');
  const video = $('splashVideo');
  const skipBtn = $('splashSkip');
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!splash || !video || reduced) {
    return showApp(user);
  }

  $('auth').hidden = true;
  $('app').hidden = true;
  splash.classList.remove('fade-out');
  splash.hidden = false;

  let done = false;
  let safetyTimer = null;

  const finish = () => {
    if (done) return;
    done = true;
    clearTimeout(safetyTimer);
    video.onended = null;
    video.onerror = null;
    skipBtn.onclick = null;
    showApp(user);
    splash.classList.add('fade-out');
    setTimeout(() => {
      video.pause();
      splash.hidden = true;
      splash.classList.remove('fade-out');
    }, 460);
  };

  skipBtn.onclick = finish;
  video.onended = finish;
  video.onerror = finish;
  safetyTimer = setTimeout(finish, 8000);

  try {
    video.currentTime = 0;
    const playPromise = video.play();
    if (playPromise && typeof playPromise.catch === 'function') playPromise.catch(finish);
  } catch {
    finish();
  }
}

function finishAuth(data) {
  S.token = data.token;
  localStorage.setItem('pilot_token', data.token);
  $('aPass').value = '';
  showSplashThenApp(data.user);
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
      if (res.exists && res.has_password) setAuthStep('login', email);
      else if (res.exists && res.has_google && !res.has_password) {
        $('authErr').textContent = 'This email is already registered with Google Sign-In (no password required). Click Continue with Google above.';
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
$('logout').onclick = () => logout(true);

async function deleteAccount() {
  const ok = await confirmModal({
    title: 'Delete your account permanently?',
    message: 'This will permanently delete your account, all saved conversations, generated resumes, usage logs, and payment records. This action cannot be undone. Type DELETE below to confirm.',
    confirmText: 'Delete Account',
    danger: true,
    requireText: 'DELETE',
  });
  if (!ok) return;
  try {
    const d = await api('/api/auth/account', 'DELETE', { confirmation: 'DELETE' });
    clearLocalSession(d.message || 'Your account has been permanently deleted.');
  } catch (err) {
    toast(err.message, 'error');
  }
}
$('deleteAccountBtn').onclick = deleteAccount;

/* ---------- View Switching & Admin-Controlled Features ---------- */
async function loadFeatures() {
  try {
    const f = await api('/api/features');
    S.features = f;
    $('navCareer').hidden = !f.career_advisor_enabled;
    $('navResume').hidden = !f.resume_enabled;
    $('navBilling').hidden = !f.billing_enabled;
    $('featureNav').hidden = !f.career_advisor_enabled && !f.resume_enabled && !f.billing_enabled;
    if (S.view === 'career' && !f.career_advisor_enabled) switchView('chat');
    if (S.view === 'resume' && !f.resume_enabled) switchView('chat');
    if (S.view === 'billing' && !f.billing_enabled) switchView('chat');
  } catch {
    // Non-critical
  }
}

function syncComposerState() {
  const sendBtn = $('send');
  const input = $('input');
  const dailyFull = !S.isUnlimited && typeof S.dailyLimit === 'number' && S.dailyLimit >= 0 && S.usedToday >= S.dailyLimit;
  const chatFull = !S.isUnlimited && S.chatUserTurns >= 2;
  S.limitLocked = dailyFull || chatFull;

  if (dailyFull) {
    sendBtn.disabled = true;
    input.disabled = true;
    input.placeholder = 'Daily limit reached — open Billing or contact admin';
    $('provider').textContent = `Daily limit reached (${S.usedToday} / ${S.dailyLimit}).`;
  } else if (chatFull) {
    sendBtn.disabled = true;
    input.disabled = true;
    input.placeholder = 'Chat limit reached (2/2) — click + New chat to continue';
    $('provider').textContent = 'New chat limit reached. Click "+ New chat" to continue.';
  } else {
    input.disabled = false;
    sendBtn.disabled = !!S.busy;
    input.placeholder = 'Message PANDAOX…';
    $('provider').textContent = 'Enter to send · Shift+Enter for a new line';
  }
}

function renderUsageBar(used, limit, isUnlimited = false) {
  const box = $('usageBox');
  if (!box) return;
  S.usedToday = Number(used || 0);
  S.isUnlimited = !!isUnlimited || limit === -1;
  S.dailyLimit = S.isUnlimited ? -1 : (typeof limit === 'number' ? limit : S.dailyLimit);
  box.hidden = false;
  const fill = $('usageFill');
  if (S.isUnlimited) {
    $('usageLabel').textContent = `${S.usedToday} used · ∞ Unlimited`;
    fill.style.width = '100%';
    fill.className = 'usage-fill';
    syncComposerState();
    return;
  }
  if (typeof S.dailyLimit !== 'number') return;
  $('usageLabel').textContent = `${S.usedToday} / ${S.dailyLimit} today`;
  const pct = S.dailyLimit > 0 ? Math.min(100, Math.round((S.usedToday / S.dailyLimit) * 100)) : 100;
  fill.style.width = pct + '%';
  fill.className = 'usage-fill' + (pct >= 100 ? ' full' : pct >= 80 ? ' warn' : '');
  syncComposerState();
}

async function loadUsage() {
  if (!S.token) return;
  try {
    const u = await api('/api/usage');
    renderUsageBar(u.used_today, u.daily_limit, !!u.is_unlimited);
  } catch {
    // Non-critical
  }
}

function switchView(view) {
  S.view = view;
  closeSidebar();
  const isChat = view === 'chat';
  $('messages').hidden = !isChat;
  $('chatComposer').hidden = !isChat;
  $('mode').hidden = !isChat;
  $('panelBilling').hidden = view !== 'billing';
  $('panelResume').hidden = view !== 'resume';
  $('panelCareer').hidden = view !== 'career';

  document.querySelectorAll('.feature-btn').forEach(b => b.classList.toggle('active', b.dataset.view === view));

  if (view === 'billing') {
    $('chatTitle').textContent = 'Billing & Plans';
    loadBilling();
  } else if (view === 'resume') {
    $('chatTitle').textContent = 'Create Your Resume';
    loadResumes();
  } else if (view === 'career') {
    $('chatTitle').textContent = 'Career & Skill Advisor';
    loadCareers();
  } else {
    $('chatTitle').textContent = S.chatId ? $('chatTitle').textContent : 'New chat';
  }
}

document.querySelectorAll('.feature-btn').forEach(btn => {
  btn.onclick = () => switchView(btn.dataset.view);
});
document.querySelectorAll('[data-back-chat]').forEach(btn => {
  btn.onclick = () => switchView('chat');
});

/* ---------- Billing & Plans ---------- */
async function loadBilling() {
  try {
    const d = await api('/api/billing/plans');
    $('billingNotice').textContent = d.billing_notice || 'Choose a plan that fits your daily goals.';
    const acc = d.account;
    const banner = $('billingAccount');
    banner.innerHTML = '';
    if (acc) {
      const statusClass = acc.payment_status === 'paid' ? 'good' : (acc.payment_status === 'pending' ? 'warn' : (acc.payment_status === 'failed' || acc.payment_status === 'expired' ? 'bad' : ''));
      const left = document.createElement('div');
      left.innerHTML = `<strong>Current plan:</strong> ${escapeHtml(acc.plan_slug.toUpperCase())} &nbsp; <span class="pill ${statusClass}">${escapeHtml(acc.payment_status)}</span>${acc.is_unlimited ? ' &nbsp; <span class="pill good">∞ Unlimited</span>' : ''}`;
      const right = document.createElement('div');
      right.className = 'muted small';
      right.textContent = acc.is_unlimited
        ? `Today's conversations: ${acc.used_today} · Unlimited access enabled`
        : `Today's conversations: ${acc.used_today} / ${acc.daily_limit} (${acc.remaining_today} left)`;
      banner.append(left, right);
      renderUsageBar(acc.used_today, acc.daily_limit, !!acc.is_unlimited);
    }

    const grid = $('billingPlans');
    grid.innerHTML = '';
    (d.plans || []).forEach(p => {
      const isCurrent = acc && acc.plan_slug === p.slug;
      const card = document.createElement('div');
      card.className = 'plan-card' + (isCurrent ? ' current' : '');
      const priceStr = Number(p.price) === 0 ? 'Free' : `${escapeHtml(p.currency)} ${p.price}`;
      const cycleStr = Number(p.price) === 0 ? '' : `<span> / ${escapeHtml(p.cycle)}</span>`;
      card.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:.5rem">
          <strong>${escapeHtml(p.name)}</strong>
          ${isCurrent ? '<span class="pill good">Current</span>' : ''}
        </div>
        <div class="plan-price">${priceStr}${cycleStr}</div>
        <p class="muted small" style="margin:0">${escapeHtml(p.description || '')}</p>
        <div class="pill">${p.daily_limit} conversations / day</div>
        <ul class="plan-features">${(p.features || []).map(f => `<li>${escapeHtml(f)}</li>`).join('')}</ul>
      `;
      if (!isCurrent) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'btn primary block';
        b.textContent = Number(p.price) === 0 ? 'Free Plan' : 'Request Upgrade';
        b.onclick = () => toast(`To switch to ${p.name}, contact the PANDAOX admin to confirm payment and activate your plan.`, 'info');
        card.appendChild(b);
      }
      grid.appendChild(card);
    });
  } catch (err) {
    toast(err.message, 'error');
  }
}

/* ---------- Create Your Resume ---------- */
async function loadResumes() {
  try {
    const d = await api('/api/resume/list');
    const list = $('resumeList');
    list.innerHTML = '';
    if (!d.resumes.length) {
      list.innerHTML = '<span class="muted small">No saved resumes yet.</span>';
      return;
    }
    d.resumes.forEach(r => {
      const row = document.createElement('div');
      row.className = 'saved-item';
      const openBtn = document.createElement('button');
      openBtn.type = 'button';
      openBtn.className = 'open';
      openBtn.textContent = r.title;
      openBtn.onclick = () => showResumePreview(r.content);
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'del';
      delBtn.textContent = 'Delete';
      delBtn.onclick = async () => {
        const ok = await confirmModal({
          title: 'Delete saved resume?',
          message: `"${r.title}" will be permanently deleted from your account.`,
          confirmText: 'Delete',
          danger: true,
        });
        if (!ok) return;
        try {
          await api('/api/resume/' + r.id, 'DELETE');
          toast('Resume deleted.', 'success');
          loadResumes();
        } catch (err) {
          toast(err.message, 'error');
        }
      };
      row.append(openBtn, delBtn);
      list.appendChild(row);
    });
  } catch (err) {
    toast(err.message, 'error');
  }
}

function showResumePreview(md) {
  S.currentResumeMd = md || '';
  const el = $('resumePreview');
  el.classList.remove('muted');
  el.replaceChildren(render(md || ''));
  $('rCopyBtn').disabled = !S.currentResumeMd;
  $('rPrintBtn').disabled = !S.currentResumeMd;
}

$('resumeForm').onsubmit = async e => {
  e.preventDefault();
  const btn = $('rGenerateBtn');
  btn.disabled = true;
  btn.textContent = 'Generating resume…';
  try {
    const payload = {
      full_name: $('rName').value.trim(),
      target_role: $('rRole').value.trim(),
      email: $('rEmail').value.trim(),
      phone: $('rPhone').value.trim(),
      location: $('rLocation').value.trim(),
      summary: $('rSummary').value.trim(),
      skills: $('rSkills').value.trim(),
      experience: $('rExp').value.trim(),
      projects: $('rProjects').value.trim(),
      education: $('rEdu').value.trim(),
    };
    const d = await api('/api/resume/generate', 'POST', payload);
    showResumePreview(d.content);
    toast('Resume generated and saved.', 'success');
    loadResumes();
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Generate Resume with AI';
  }
};

$('rCopyBtn').onclick = async () => {
  if (!S.currentResumeMd) return;
  try {
    await navigator.clipboard.writeText(S.currentResumeMd);
    toast('Resume copied to clipboard.', 'success');
  } catch {
    toast('Could not copy automatically. Please select and copy from the preview.', 'error');
  }
};

$('rPrintBtn').onclick = () => {
  if (!S.currentResumeMd) return;
  const win = window.open('', '_blank', 'width=820,height=900');
  if (!win) return toast('Please allow pop-ups to print or save as PDF.', 'error');
  win.document.write(`<!DOCTYPE html><html><head><title>Resume</title><style>body{font-family:system-ui,sans-serif;max-width:760px;margin:28px auto;line-height:1.5;color:#111}h1,h2,h3{margin:14px 0 6px}ul{margin:4px 0 10px}</style></head><body>${$('resumePreview').innerHTML}</body></html>`);
  win.document.close();
  win.focus();
  win.print();
};

/* ---------- Smart Career Path Knowledge Advisor ---------- */
async function loadCareers() {
  try {
    const d = await api('/api/careers');
    S.careers = d.careers || [];
    const sel = $('cRoleSelect');
    sel.innerHTML = '<option value="">— Choose a career path —</option>';
    S.careers.forEach(c => {
      const opt = document.createElement('option');
      opt.value = c.id;
      opt.textContent = `${c.title} (${c.category})`;
      sel.appendChild(opt);
    });
    renderCareerSkillPicker();
  } catch (err) {
    toast(err.message, 'error');
  }
}

function renderCareerSkillPicker() {
  const role = S.careers.find(c => c.id === $('cRoleSelect').value);
  S.selectedSkills.clear();
  if (!role) {
    $('cRoleDesc').textContent = '';
    $('cSkillPickerWrap').hidden = true;
    return;
  }
  $('cRoleDesc').textContent = role.description || '';
  const wrap = $('cSkillPicker');
  wrap.innerHTML = '';
  (role.skills || []).forEach(skill => {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'skill-chip';
    chip.textContent = skill;
    chip.onclick = () => {
      if (S.selectedSkills.has(skill)) {
        S.selectedSkills.delete(skill);
        chip.classList.remove('selected');
      } else {
        S.selectedSkills.add(skill);
        chip.classList.add('selected');
      }
    };
    wrap.appendChild(chip);
  });
  $('cSkillPickerWrap').hidden = !(role.skills || []).length;
}
$('cRoleSelect').onchange = renderCareerSkillPicker;

async function runCareerAnalysis(generateRoadmap) {
  const careerId = $('cRoleSelect').value;
  const customRole = $('cCustomRole').value.trim();
  if (!careerId && !customRole) {
    toast('Please choose a career role or enter a custom role.', 'error');
    return;
  }
  const extra = $('cExtraSkills').value.split(',').map(s => s.trim()).filter(Boolean);
  const skills = Array.from(new Set([...S.selectedSkills, ...extra]));
  const btn = generateRoadmap ? $('cAiPlanBtn') : $('cAnalyzeBtn');
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = generateRoadmap ? 'Building roadmap…' : 'Analyzing…';

  try {
    const d = await api('/api/careers/analyze', 'POST', {
      career_id: careerId,
      custom_role: customRole,
      skills,
      generate_roadmap: generateRoadmap,
    });
    const out = $('cResult');
    out.hidden = false;
    out.innerHTML = '';

    const summary = document.createElement('div');
    summary.className = 'card-panel';
    summary.innerHTML = `
      <div class="match-header">
        ${d.required_skills.length ? `<div class="match-score">${d.match_percent}%</div>` : ''}
        <div>
          <h3 style="margin:0">${escapeHtml(d.role_title)}</h3>
          <p class="muted small" style="margin:.2rem 0 0">${escapeHtml(d.category || '')} ${d.required_skills.length ? `· ${d.matched_skills.length} of ${d.required_skills.length} core skills matched` : ''}</p>
        </div>
      </div>
      ${d.matched_skills.length ? `<div><strong class="small">Skills You Already Have</strong><div class="skill-chips" style="margin-top:.35rem">${d.matched_skills.map(s => `<span class="skill-chip have">${escapeHtml(s)}</span>`).join('')}</div></div>` : ''}
      ${d.missing_skills.length ? `<div><strong class="small">Skill Gaps to Learn Next</strong><div class="skill-chips" style="margin-top:.35rem">${d.missing_skills.map(s => `<span class="skill-chip gap">${escapeHtml(s)}</span>`).join('')}</div></div>` : ''}
      ${d.roadmap.length ? `<div><strong class="small">Core Learning Roadmap</strong><ol class="roadmap-list" style="margin-top:.35rem">${d.roadmap.map(r => `<li>${escapeHtml(r)}</li>`).join('')}</ol></div>` : ''}
      ${d.projects.length ? `<div><strong class="small">Recommended Projects</strong><ul class="roadmap-list" style="margin-top:.35rem">${d.projects.map(p => `<li>${escapeHtml(p)}</li>`).join('')}</ul></div>` : ''}
    `;
    out.appendChild(summary);

    if (d.ai_roadmap) {
      const aiCard = document.createElement('div');
      aiCard.className = 'card-panel';
      aiCard.innerHTML = '<div class="panel-bar"><h3>Personalized AI Roadmap</h3></div>';
      aiCard.appendChild(render(d.ai_roadmap));
      out.appendChild(aiCard);
    }
    toast(generateRoadmap ? 'Personalized learning roadmap ready!' : 'Skill gap analysis complete.', 'success');
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = origText;
  }
}
$('cAnalyzeBtn').onclick = () => runCareerAnalysis(false);
$('cAiPlanBtn').onclick = () => runCareerAnalysis(true);

/* ---------- Chat list ---------- */
async function loadChats() {
  try {
    const { chats } = await api('/api/chats');
    const list = $('chatList'); list.innerHTML = '';
    chats.forEach(c => {
      const row = document.createElement('div');
      row.className = 'chat-item' + (c.id === S.chatId && S.view === 'chat' ? ' active' : '');
      const t = document.createElement('button'); t.className = 't'; t.textContent = c.title || 'Untitled';
      t.onclick = () => openChat(c.id);
      const d = document.createElement('button'); d.className = 'd'; d.textContent = '✕';
      d.setAttribute('aria-label', 'Delete chat'); d.onclick = () => removeChat(c.id);
      row.append(t, d); list.append(row);
    });
  } catch {
    // Non-critical
  }
}

async function openChat(id) {
  closeSidebar();
  switchView('chat');
  try {
    const d = await api('/api/chats/' + id);
    S.chatId = d.id; $('chatTitle').textContent = d.title;
    S.chatUserTurns = (d.messages || []).filter(m => m.role === 'user').length;
    $('messages').innerHTML = '';
    d.messages.forEach(m => addMessage(m.role, m.content));
    syncComposerState();
    scrollDown(); loadChats();
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function removeChat(id) {
  const ok = await confirmModal({
    title: 'Delete this conversation?',
    message: 'This chat and its messages will be permanently removed from your history.',
    confirmText: 'Delete',
    danger: true,
  });
  if (!ok) return;
  try {
    await api('/api/chats/' + id, 'DELETE');
    if (id === S.chatId) newChat();
    loadChats();
    toast('Conversation deleted.', 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

function newChat() {
  S.chatId = null;
  S.chatUserTurns = 0;
  if (S.view !== 'chat') switchView('chat');
  $('chatTitle').textContent = 'New chat';
  $('messages').replaceChildren(emptyEl); emptyEl.hidden = false;
  syncComposerState();
  closeSidebar();
  if (!S.limitLocked) $('input').focus();
  loadChats();
}
$('newChat').onclick = newChat;

/* ---------- Rendering ---------- */
function escapeHtml(str) {
  return String(str || '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

marked.setOptions({ gfm: true, breaks: true });

function normalizeHref(raw) {
  let href = String(raw || '').trim();
  if (!href) return '';
  if (/^(mailto:|#)/i.test(href)) return href;
  if (/^https?:\/\//i.test(href)) return href;
  if (/^\/\//.test(href)) return 'https:' + href;
  if (/^(javascript|data|vbscript):/i.test(href)) return '';
  // Bare domain like "www.google.com" or "docs.python.org/3/"
  if (/^[a-z0-9-]+(\.[a-z0-9-]+)+([/?#].*)?$/i.test(href)) {
    return 'https://' + href;
  }
  return href;
}

function render(md) {
  const wrap = document.createElement('div');
  wrap.innerHTML = DOMPurify.sanitize(marked.parse(md || ''), { ADD_ATTR: ['target', 'rel'] });

  // Force all links to have valid absolute URLs and open safely in a new tab
  wrap.querySelectorAll('a').forEach(a => {
    const fixed = normalizeHref(a.getAttribute('href'));
    if (!fixed || /^(javascript|data|vbscript):/i.test(fixed)) {
      a.removeAttribute('href');
      return;
    }
    a.setAttribute('href', fixed);
    if (/^https?:\/\//i.test(fixed)) {
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    }
  });

  // Auto-linkify plain "www.example.com" text outside <a>, <code>, and <pre>
  const walker = document.createTreeWalker(wrap, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (!node.nodeValue || !/\bwww\.[a-z0-9-]+(\.[a-z0-9-]+)+/i.test(node.nodeValue)) {
        return NodeFilter.FILTER_REJECT;
      }
      const p = node.parentElement;
      if (p && p.closest('a, code, pre')) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const textNodes = [];
  while (walker.nextNode()) textNodes.push(walker.currentNode);
  textNodes.forEach(node => {
    const frag = document.createDocumentFragment();
    const parts = node.nodeValue.split(/(www\.[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:\/[^\s),.;]*)?)/gi);
    parts.forEach(part => {
      if (/^www\./i.test(part)) {
        const a = document.createElement('a');
        a.href = 'https://' + part;
        a.textContent = part;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        frag.appendChild(a);
      } else if (part) {
        frag.appendChild(document.createTextNode(part));
      }
    });
    node.replaceWith(frag);
  });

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
  if (S.limitLocked) {
    toast($('input').placeholder || 'Limit reached.', 'error');
    return;
  }
  if (S.view !== 'chat') switchView('chat');
  S.busy = true; $('send').disabled = true;
  $('input').value = ''; autosize();
  addMessage('user', text);
  const pending = addMessage('assistant', '');
  pending.innerHTML = '<span class="dots"><span></span><span></span><span></span></span>';
  try {
    const d = await api('/api/chat', 'POST', { chat_id: S.chatId, message: text, mode: $('mode').value });
    const firstTurn = !S.chatId;
    S.chatId = d.chat_id;
    S.chatUserTurns += 1;
    pending.replaceChildren(render(d.reply)); scrollDown();
    if (d.title) $('chatTitle').textContent = d.title;
    if (typeof d.used_today === 'number' && typeof d.daily_limit === 'number') {
      renderUsageBar(d.used_today, d.daily_limit, !!d.is_unlimited);
    }
    if (firstTurn) loadChats();
  } catch (err) {
    if (err.data && err.data.chat_limit_reached) {
      S.chatUserTurns = Math.max(S.chatUserTurns, 2);
      pending.innerHTML = '';
      const msg = document.createElement('p');
      msg.style.margin = '0 0 .65rem';
      msg.textContent = err.message;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn primary';
      btn.textContent = '+ New chat';
      btn.onclick = newChat;
      pending.append(msg, btn);
    } else if (err.status === 429 && err.data && typeof err.data.daily_limit === 'number') {
      renderUsageBar(err.data.used_today, err.data.daily_limit, false);
      pending.textContent = err.message;
    } else {
      pending.textContent = err.status === 429
        ? err.message
        : 'Could not get a reply: ' + err.message;
    }
    toast(err.message, 'error');
  } finally {
    S.busy = false;
    syncComposerState();
    if (!S.limitLocked) $('input').focus();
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
  try {
    const d = await api('/api/auth/me');
    showApp(d.user);
  } catch {
    showAuth();
  }
})();
