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
  features: { billing_enabled: true, resume_enabled: true, career_advisor_enabled: true, study_planner_enabled: true, default_daily_limit: 20 },
  careers: [],
  selectedSkills: new Set(),
  currentResumeMd: '',
  isUnlimited: false,
  dailyLimit: null,
  usedToday: 0,
  chatUserTurns: 0,
  limitLocked: false,
  pendingImage: null, // { mime_type, data, data_url, name }
  studyTimer: null,
  firebaseInitDone: false,
  deferredInstallPrompt: null,
  swReg: null,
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

function confirmModal({ title, message, confirmText = 'Confirm', cancelText = 'Cancel', danger = false, requireText = '', onConfirm = null }) {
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
    okBtn.onclick = () => {
      if (typeof onConfirm === 'function') {
        try { onConfirm(); } catch { /* ignore */ }
      }
      close(true);
    };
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
  S.authEmail = '';
  $('aEmail').value = '';
  try {
    if (window.google && window.google.accounts && window.google.accounts.id) {
      window.google.accounts.id.disableAutoSelect();
    }
  } catch { /* ignore */ }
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
  startStudyReminderPoller();
  ensureFcmTokenRegistered();
  armBackButtonGuard();
  switchView('chat');
  newChat();
}

/* ---------- Mobile Back Button Exit Guard ---------- */
let _backGuardArmed = false;
let _allowExit = false;

function armBackButtonGuard() {
  if (_backGuardArmed) return;
  try {
    history.pushState({ pandaoxApp: true }, '', window.location.href);
    _backGuardArmed = true;
  } catch { /* ignore */ }
}

window.addEventListener('popstate', async () => {
  if (_allowExit || !S.token || $('app').hidden) return;

  // 1. If a custom modal is already open, close it cleanly and stay in app.
  if (!$('modalOverlay').hidden) {
    $('modalCancel').click();
    history.pushState({ pandaoxApp: true }, '', window.location.href);
    return;
  }
  // 2. If the mobile sidebar is open, close it cleanly.
  if ($('sidebar').classList.contains('open')) {
    closeSidebar();
    history.pushState({ pandaoxApp: true }, '', window.location.href);
    return;
  }
  // 3. If on a tool view (Study Planner, Resume, Career, Billing, Settings), return to Chat first.
  if (S.view !== 'chat') {
    switchView('chat');
    history.pushState({ pandaoxApp: true }, '', window.location.href);
    return;
  }
  // 4. On main dashboard, show "Close PANDAOX?" option.
  // Do NOT push a new history guard before asking, so Close App cleanly exits instead of looping.
  let closedSync = false;
  const shouldClose = await confirmModal({
    title: 'Close PANDAOX?',
    message: 'Do you want to exit and close the app?',
    confirmText: 'Close App',
    cancelText: 'Stay',
    danger: true,
    onConfirm: () => {
      _allowExit = true;
      try {
        window.close();
        closedSync = !!window.closed;
      } catch { /* ignore */ }
    },
  });
  if (shouldClose) {
    setTimeout(() => {
      if (closedSync || window.closed) return;
      try {
        if (history.length > 1) {
          history.back();
        }
      } catch { /* ignore */ }
      // Keep _allowExit = true so a single Back press exits if the browser blocks closing the root window.
      toast('Press Back once more or swipe up to close PANDAOX.', 'info');
    }, 120);
  } else {
    // User chose Stay — re-arm the back-button guard.
    history.pushState({ pandaoxApp: true }, '', window.location.href);
  }
});

async function ensureFcmTokenRegistered() {
  if (!S.token || !isNotificationsEnabled() || !('serviceWorker' in navigator)) return { fcmReady: false, serverPushReady: false };
  try {
    const fcfg = await api('/api/firebase-config');
    if (fcfg.enabled && fcfg.fcm_ready) {
      const reg = await navigator.serviceWorker.register('/firebase-messaging-sw.js');
      await loadScriptOnce('https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js');
      await loadScriptOnce('https://www.gstatic.com/firebasejs/10.14.1/firebase-messaging-compat.js');
      if (!window.firebase.apps.length) window.firebase.initializeApp(fcfg.config);
      const messaging = window.firebase.messaging();
      const token = await messaging.getToken({ vapidKey: fcfg.vapid_key, serviceWorkerRegistration: reg });
      if (token) {
        localStorage.setItem('pandaox_fcm_token', token);
        await api('/api/study-planner/fcm-token', 'POST', { token });
      }
    }
    return { fcmReady: !!fcfg.fcm_ready, serverPushReady: !!fcfg.server_push_ready };
  } catch {
    return { fcmReady: false, serverPushReady: false };
  }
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
  if (S.studyTimer) { clearInterval(S.studyTimer); S.studyTimer = null; }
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
  showApp(data.user);
}

/* ---------- Full-Screen Privacy Policy & Terms Gate ---------- */
function openPolicyModal({ privacyPolicy = '', termsPolicy = '', viewOnly = false } = {}) {
  return new Promise(resolve => {
    const overlay = $('policyOverlay');
    const pText = $('policyPrivacyText');
    const tText = $('policyTermsText');
    const checks = $('policyCheckSection');
    const chkP = $('chkPrivacy');
    const chkT = $('chkTerms');
    const okBtn = $('policyAcceptBtn');
    const cancelBtn = $('policyCancelBtn');
    const sub = $('policySubtitle');

    pText.textContent = privacyPolicy || (S.features && S.features.privacy_policy) || 'We respect your privacy and protect your account data.';
    tText.textContent = termsPolicy || (S.features && S.features.terms_policy) || 'Use PANDAOX responsibly and follow all applicable rules and plan limits.';
    chkP.checked = false;
    chkT.checked = false;

    if (viewOnly) {
      sub.textContent = 'Current PANDAOX Privacy Policy and Terms & Policies set by the administrator.';
      checks.hidden = true;
      okBtn.hidden = true;
      cancelBtn.textContent = 'Close';
    } else {
      sub.textContent = 'Please read and accept both boxes below to create your PANDAOX account.';
      checks.hidden = false;
      okBtn.hidden = false;
      okBtn.disabled = true;
      okBtn.textContent = 'Accept & Create Account';
      cancelBtn.textContent = 'Cancel';
    }

    const syncOk = () => { okBtn.disabled = !(chkP.checked && chkT.checked); };
    chkP.onchange = syncOk;
    chkT.onchange = syncOk;

    const finish = accepted => {
      overlay.hidden = true;
      chkP.onchange = null;
      chkT.onchange = null;
      okBtn.onclick = null;
      cancelBtn.onclick = null;
      resolve(accepted);
    };
    okBtn.onclick = () => { if (chkP.checked && chkT.checked) finish(true); };
    cancelBtn.onclick = () => finish(false);
    overlay.hidden = false;
  });
}

if ($('viewPoliciesBtn')) {
  $('viewPoliciesBtn').onclick = () => openPolicyModal({ viewOnly: true });
}

async function handleGoogleAccessToken(tokenResponse) {
  $('authErr').textContent = '';
  if (!tokenResponse || tokenResponse.error) {
    if (tokenResponse && tokenResponse.error !== 'popup_closed_by_user') {
      $('authErr').textContent = 'Google sign-in was cancelled or failed. Please try again.';
    }
    return;
  }
  try {
    const d = await api('/api/auth/google', 'POST', { access_token: tokenResponse.access_token });
    finishAuth(d);
  } catch (err) {
    if (err.status === 428 && err.data && err.data.requires_policy_acceptance) {
      const accepted = await openPolicyModal({
        privacyPolicy: err.data.privacy_policy,
        termsPolicy: err.data.terms_policy,
      });
      if (!accepted) {
        $('authErr').textContent = 'Account creation cancelled — you must accept both Privacy Policy and Terms & Policies.';
        return;
      }
      try {
        const d2 = await api('/api/auth/google', 'POST', {
          access_token: tokenResponse.access_token,
          accepted_policies: true,
        });
        finishAuth(d2);
      } catch (err2) {
        $('authErr').textContent = err2.message;
      }
      return;
    }
    $('authErr').textContent = err.message;
  }
}

function initGoogleOAuth(attempt = 0) {
  if (!S.googleClientId || S.googleReady) return;
  const oauth2 = window.google && window.google.accounts && window.google.accounts.oauth2;
  if (!oauth2) {
    if (attempt < 20) setTimeout(() => initGoogleOAuth(attempt + 1), 250);
    return;
  }
  S.googleTokenClient = oauth2.initTokenClient({
    client_id: S.googleClientId,
    scope: 'openid email profile',
    callback: handleGoogleAccessToken,
  });
  // Always keep our clean generic "Continue with Google" button visible
  // so no email/name is shown before the user clicks it.
  $('googleRenderSlot').hidden = true;
  $('googleFallbackBtn').hidden = false;
  S.googleReady = true;
}

async function initAuthConfig() {
  try {
    const cfg = await api('/api/config');
    if (cfg.google_enabled && cfg.google_client_id) {
      S.googleClientId = cfg.google_client_id;
      initGoogleOAuth();
    }
  } catch {
    // Keep fallback button visible if config request fails
  }
}

$('googleFallbackBtn').onclick = () => {
  $('authErr').textContent = '';
  if (!S.googleClientId) {
    $('authErr').textContent = 'Google Sign-In is ready — add GOOGLE_CLIENT_ID to .env (and Render Environment Variables) to enable it.';
    return;
  }
  if (!S.googleTokenClient) {
    initGoogleOAuth();
    $('authErr').textContent = 'Google Sign-In is loading. Please click Continue with Google again in a moment.';
    return;
  }
  // Open Google's official account chooser ONLY when clicked
  S.googleTokenClient.requestAccessToken({ prompt: 'select_account' });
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

      let acceptedPolicies = false;
      if (!S.features || S.features.require_policy_acceptance !== false) {
        acceptedPolicies = await openPolicyModal({
          privacyPolicy: S.features && S.features.privacy_policy,
          termsPolicy: S.features && S.features.terms_policy,
        });
        if (!acceptedPolicies) {
          throw new Error('Please accept both Privacy Policy and Terms & Policies to create your account.');
        }
      }
      const d = await api('/api/auth/register', 'POST', { name, email, password, accepted_policies: acceptedPolicies });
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

/* ---------- View Switching, Maintenance Overlay & 2s Real-Time Sync ---------- */
function applyFeatureFlags(f) {
  if (!f) return;
  S.features = f;
  $('navCareer').hidden = !f.career_advisor_enabled;
  $('navResume').hidden = !f.resume_enabled;
  $('navBilling').hidden = !f.billing_enabled;
  if ($('navStudy')) $('navStudy').hidden = !f.study_planner_enabled;
  if ($('navPpt')) $('navPpt').hidden = f.ppt_maker_enabled === false;
  if ($('navDocs')) $('navDocs').hidden = f.docs_maker_enabled === false;
  if ($('navMindmap')) $('navMindmap').hidden = f.mindmap_enabled === false;
  if ($('navQpaper')) $('navQpaper').hidden = f.qpaper_enabled === false;
  if ($('navHandwrite')) $('navHandwrite').hidden = f.handwrite_enabled === false;
  $('featureNav').hidden =
    !f.career_advisor_enabled &&
    !f.resume_enabled &&
    !f.billing_enabled &&
    !f.study_planner_enabled &&
    f.ppt_maker_enabled === false &&
    f.docs_maker_enabled === false &&
    f.mindmap_enabled === false &&
    f.qpaper_enabled === false &&
    f.handwrite_enabled === false;
  if (S.view === 'ppt' && f.ppt_maker_enabled === false) switchView('chat');
  if (S.view === 'docs' && f.docs_maker_enabled === false) switchView('chat');
  if (S.view === 'mindmap' && f.mindmap_enabled === false) switchView('chat');
  if (S.view === 'qpaper' && f.qpaper_enabled === false) switchView('chat');
  if (S.view === 'handwrite' && f.handwrite_enabled === false) switchView('chat');
  if (S.view === 'study' && !f.study_planner_enabled) switchView('chat');
  if (S.view === 'career' && !f.career_advisor_enabled) switchView('chat');
  if (S.view === 'resume' && !f.resume_enabled) switchView('chat');
  if (S.view === 'billing' && !f.billing_enabled) switchView('chat');
  if ($('convertChatQaBtn')) $('convertChatQaBtn').hidden = f.qa_convert_enabled === false || S.view !== 'chat' || !document.querySelector('#messages article.msg.assistant');

  const overlay = $('maintenanceOverlay');
  const msgEl = $('maintenanceMessage');
  if (overlay) {
    const isMaint = !!f.maintenance_mode;
    overlay.hidden = !isMaint;
    if (msgEl && f.maintenance_message) {
      msgEl.textContent = f.maintenance_message;
    }
  }
}

async function loadFeatures() {
  try {
    const f = await api('/api/features');
    applyFeatureFlags(f);
  } catch {
    // Non-critical
  }
}

let _syncTimer = null;
let _syncBusy = false;
let _lastUserChatsStamp = '';
let _lastUserStudyStamp = '';
let _lastBillingNotice = '';

async function realtimeSyncTick() {
  if (_syncBusy || document.visibilityState === 'hidden') return;
  _syncBusy = true;
  try {
    const d = await api('/api/sync');
    applyFeatureFlags(d);

    if (d.session_revoked && S.token) {
      clearLocalSession(d.revoked_reason || 'Your session has ended. Please sign in again.');
      return;
    }

    if (d.user_sync && S.token && !$('app').hidden) {
      const u = d.user_sync;
      let userChanged = false;
      if (S.user) {
        if (u.name && S.user.name !== u.name) {
          S.user.name = u.name;
          if ($('userName')) $('userName').textContent = u.name;
          userChanged = true;
        }
        if (S.user.plan_slug !== u.plan_slug || S.user.payment_status !== u.payment_status || S.user.is_unlimited !== u.is_unlimited || S.user.study_weekly_bypass !== u.study_weekly_bypass) {
          S.user.plan_slug = u.plan_slug;
          S.user.payment_status = u.payment_status;
          S.user.is_unlimited = u.is_unlimited;
          S.user.study_weekly_bypass = u.study_weekly_bypass;
          userChanged = true;
        }
      }

      const limitChanged = (S.isUnlimited !== !!u.is_unlimited) || (S.dailyLimit !== u.daily_limit) || (S.usedToday !== u.used_today);
      if (limitChanged) {
        renderUsageBar(u.used_today, u.daily_limit, !!u.is_unlimited);
      }
      if ((userChanged || _lastBillingNotice !== (d.billing_notice || '')) && S.view === 'billing') {
        loadBilling();
      }
      _lastBillingNotice = d.billing_notice || '';

      if (userChanged && S.view === 'settings') {
        loadSettingsView();
      }

      const chatsStamp = `${u.chats_count}|${u.chats_updated_at || ''}|${u.active_chat_msgs || 0}`;
      if (_lastUserChatsStamp && _lastUserChatsStamp !== chatsStamp && !S.busy) {
        await loadChats();
        if (S.chatId && S.view === 'chat') {
          try { await openChat(S.chatId); } catch { /* deleted on another device */ }
        }
      }
      _lastUserChatsStamp = chatsStamp;

      const studyStamp = `${u.study_count}|${u.study_stamp || ''}`;
      if ((_lastUserStudyStamp && _lastUserStudyStamp !== studyStamp) || (userChanged && S.view === 'study')) {
        if (S.view === 'study') loadStudyPlans();
      }
      _lastUserStudyStamp = studyStamp;

      if (typeof window.refreshStudioQuotas === 'function' && (S.view === 'ppt' || S.view === 'docs' || S.view === 'mindmap' || S.view === 'qpaper' || S.view === 'career')) {
        if (userChanged || d.version !== S._lastStudioSyncVer) {
          window.refreshStudioQuotas();
        }
      }
      S._lastStudioSyncVer = d.version;
    }
  } catch {
    // Silent retry on next 1.5s tick
  } finally {
    _syncBusy = false;
  }
}

function startRealtimeSync() {
  if (_syncTimer) clearInterval(_syncTimer);
  _syncTimer = setInterval(realtimeSyncTick, 1500);
}
window.addEventListener('focus', () => realtimeSyncTick());
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') realtimeSyncTick();
});

function syncComposerState() {
  const sendBtn = $('send');
  const input = $('input');
  const dailyFull = !S.isUnlimited && typeof S.dailyLimit === 'number' && S.dailyLimit >= 0 && S.usedToday >= S.dailyLimit;
  const chatFull = !S.isUnlimited && S.chatUserTurns >= 2;
  S.limitLocked = dailyFull || chatFull;

  if (dailyFull) {
    sendBtn.disabled = true;
    input.disabled = true;
    if ($('attachBtn')) $('attachBtn').disabled = true;
    input.placeholder = 'Daily limit reached — open Billing or contact admin';
    $('provider').textContent = `Daily limit reached (${S.usedToday} / ${S.dailyLimit}).`;
  } else if (chatFull) {
    sendBtn.disabled = true;
    input.disabled = true;
    if ($('attachBtn')) $('attachBtn').disabled = true;
    input.placeholder = 'Chat limit reached (2/2) — click + New chat to continue';
    $('provider').textContent = 'New chat limit reached. Click "+ New chat" to continue.';
  } else {
    input.disabled = false;
    sendBtn.disabled = !!S.busy;
    if ($('attachBtn')) $('attachBtn').disabled = !!S.busy;
    input.placeholder = $('mode').value === 'image'
      ? 'Describe the image you want to create…'
      : 'Message PANDAOX or attach an image…';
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
  if ($('panelStudy')) $('panelStudy').hidden = view !== 'study';
  if ($('panelPpt')) $('panelPpt').hidden = view !== 'ppt';
  if ($('panelDocs')) $('panelDocs').hidden = view !== 'docs';
  if ($('panelMindmap')) $('panelMindmap').hidden = view !== 'mindmap';
  if ($('panelQpaper')) $('panelQpaper').hidden = view !== 'qpaper';
  if ($('panelHandwrite')) $('panelHandwrite').hidden = view !== 'handwrite';
  $('panelSettings').hidden = view !== 'settings';
  if ($('convertChatQaBtn')) {
    $('convertChatQaBtn').hidden = !isChat || (S.features && S.features.qa_convert_enabled === false) || !document.querySelector('#messages article.msg.assistant');
  }

  document.querySelectorAll('.feature-btn').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  if ($('openSettingsBtn')) $('openSettingsBtn').classList.toggle('active', view === 'settings');

  if (view === 'billing') {
    $('chatTitle').textContent = 'Billing & Plans';
    loadBilling();
  } else if (view === 'ppt') {
    $('chatTitle').textContent = 'AI PPT Maker';
    if (window.initPptView) window.initPptView();
  } else if (view === 'docs') {
    $('chatTitle').textContent = 'AI Docs Maker';
    if (window.initDocsView) window.initDocsView();
  } else if (view === 'mindmap') {
    $('chatTitle').textContent = 'AI Mind Map & Diagram Maker';
    if (window.initMindmapView) window.initMindmapView();
  } else if (view === 'qpaper') {
    $('chatTitle').textContent = 'AI Question Paper Generator';
    if (window.initQpaperView) window.initQpaperView();
  } else if (view === 'handwrite') {
    $('chatTitle').textContent = 'AI HandWrite Studio';
    if (window.initHandwriteView) window.initHandwriteView();
  } else if (view === 'resume') {
    $('chatTitle').textContent = 'Create Your Resume';
    loadResumes();
  } else if (view === 'career') {
    $('chatTitle').textContent = 'Career & Skill Advisor';
    loadCareers();
  } else if (view === 'study') {
    $('chatTitle').textContent = 'Study Planner';
    initStudyTimeSelectors();
    loadStudyPlans();
  } else if (view === 'settings') {
    $('chatTitle').textContent = 'Settings';
    syncInstallButton();
    loadSettingsView();
  } else {
    $('chatTitle').textContent = S.chatId ? $('chatTitle').textContent : 'New chat';
  }
}

async function loadSettingsView() {
  const user = S.user || {};
  $('setProfileName').textContent = user.name || 'User';
  $('setProfileEmail').textContent = user.email || '—';
  const avatar = $('setAvatar');
  if (user.picture) {
    avatar.innerHTML = `<img src="${escapeHtml(user.picture)}" alt="${escapeHtml(user.name || 'Profile')}">`;
  } else {
    avatar.textContent = (user.name || user.email || 'U').trim().charAt(0).toUpperCase();
  }
  const stPill = $('setAccountStatus');
  const suspended = user.status === 'suspended';
  stPill.textContent = suspended ? 'Suspended' : 'Active';
  stPill.className = 'pill ' + (suspended ? 'bad' : 'good');

  try {
    const [meData, usageData, billingData] = [
      await api('/api/auth/me'),
      await api('/api/usage'),
      await api('/api/billing/plans'),
    ];
    if (meData.user) {
      S.user = meData.user;
      $('setProfileName').textContent = meData.user.name || 'User';
      $('setProfileEmail').textContent = meData.user.email || '—';
      $('userName').textContent = meData.user.name || meData.user.email;
    }
    const planObj = (billingData.plans || []).find(p => p.slug === usageData.plan_slug);
    $('setPlanName').textContent = planObj ? planObj.name : String(usageData.plan_slug || 'free').toUpperCase();

    const payStatus = String(usageData.payment_status || 'free').toLowerCase();
    const payPill = $('setPaymentStatus');
    payPill.textContent = payStatus;
    payPill.className = 'pill ' + (payStatus === 'paid' ? 'good' : (payStatus === 'pending' ? 'warn' : (payStatus === 'failed' || payStatus === 'expired' ? 'bad' : '')));

    renderUsageBar(usageData.used_today, usageData.daily_limit, !!usageData.is_unlimited);
    $('setDailyUsage').textContent = usageData.is_unlimited
      ? `${usageData.used_today} used · ∞ Unlimited`
      : `${usageData.used_today} / ${usageData.daily_limit} today (${usageData.remaining_today} left)`;

    const exp = billingData.account && billingData.account.plan_expires_at;
    if (exp) {
      $('setExpiryRow').hidden = false;
      $('setPlanExpiry').textContent = new Date(exp).toLocaleDateString();
    } else {
      $('setExpiryRow').hidden = true;
    }
    $('setOpenBillingBtn').hidden = !billingData.billing_enabled;
  } catch (err) {
    toast(err.message, 'error');
  }
}

if ($('openSettingsBtn')) $('openSettingsBtn').onclick = () => switchView('settings');
if ($('setOpenBillingBtn')) $('setOpenBillingBtn').onclick = () => switchView('billing');
if ($('settingsLogoutBtn')) $('settingsLogoutBtn').onclick = () => logout(true);

document.querySelectorAll('.feature-btn').forEach(btn => {
  btn.onclick = () => switchView(btn.dataset.view);
});
document.querySelectorAll('[data-back-chat]').forEach(btn => {
  btn.onclick = () => switchView('chat');
});

function fmtMoney(amount, currency = 'INR') {
  const cur = String(currency || 'INR').toUpperCase();
  const sym = cur === 'INR' ? '₹' : (cur === 'USD' ? '$' : (cur === 'EUR' ? '€' : `${cur} `));
  const num = Number(amount || 0);
  const formatted = Number.isInteger(num) ? String(num) : num.toFixed(2);
  return `${sym}${formatted}`;
}

/* ---------- Study Planner + Firebase Push Reminders ---------- */
function initStudyTimeSelectors() {
  const hr = $('stHour');
  const mn = $('stMinute');
  if (!hr || hr.options.length) return;
  for (let h = 1; h <= 12; h++) {
    const o = document.createElement('option');
    o.value = String(h);
    o.textContent = String(h).padStart(2, '0');
    if (h === 7) o.selected = true;
    hr.appendChild(o);
  }
  for (let m = 0; m < 60; m++) {
    const o = document.createElement('option');
    o.value = String(m);
    o.textContent = String(m).padStart(2, '0');
    if (m === 0) o.selected = true;
    mn.appendChild(o);
  }
}

function isNotificationsEnabled() {
  return (
    typeof Notification !== 'undefined' &&
    Notification.permission === 'granted' &&
    localStorage.getItem('pandaox_notify_disabled') !== '1'
  );
}

function syncNotifyUI(serverPushReady = false, fcmReady = false) {
  const btn = $('enablePushBtn');
  const status = $('studyNotifyStatus');
  if (!btn || !status) return;
  if (isNotificationsEnabled()) {
    btn.textContent = 'Disable Notifications';
    btn.className = 'btn danger';
    if (serverPushReady && fcmReady) {
      status.textContent = 'Enabled — you will receive home-screen alerts 5 minutes before every session, even when the app is closed.';
    } else {
      status.textContent = 'Enabled — you will receive reminders 5 minutes before every session.';
    }
  } else {
    btn.textContent = 'Enable Notifications';
    btn.className = 'btn primary';
    status.textContent = 'Disabled — enable notifications to receive study reminders 5 minutes before each session.';
  }
}

async function loadStudyPlans() {
  try {
    const d = await api('/api/study-planner');
    const note = $('stWeeklyNote');
    const weeklyOpt = $('stType').querySelector('option[value="weekly"]');
    if (d.can_use_weekly) {
      weeklyOpt.textContent = 'All Days – Weekly Plan (Unlocked)';
      note.textContent = 'Weekly Plan access is active on your account.';
    } else {
      weeklyOpt.textContent = 'All Days – Weekly Plan (Subscription required)';
      note.textContent = 'Today plans are free. All-day Weekly plans require a paid subscription (or Admin bypass).';
    }

    syncNotifyUI(!!d.server_push_ready, !!d.fcm_ready);

    const list = $('studyList');
    const plans = d.plans || [];
    $('stCountBadge').textContent = `${plans.length} plan${plans.length === 1 ? '' : 's'}`;
    list.innerHTML = '';
    if (!plans.length) {
      list.innerHTML = '<div class="muted small">No study sessions scheduled yet. Add your first study time on the left!</div>';
      return;
    }

    plans.forEach(p => {
      const row = document.createElement('div');
      row.className = 'study-item' + (p.completed_today ? ' done' : '');
      const main = document.createElement('div');
      main.className = 'study-main';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = !!p.completed_today;
      cb.onchange = async () => {
        try {
          await api(`/api/study-planner/${p.id}`, 'PATCH', { completed: cb.checked });
          loadStudyPlans();
        } catch (err) {
          toast(err.message, 'error');
        }
      };
      const info = document.createElement('div');
      info.innerHTML = `
        <div class="study-title">${escapeHtml(p.title)}</div>
        <div class="study-meta">
          <span class="pill">${escapeHtml(p.time_12h)}</span>
          <span class="pill ${p.schedule_type === 'weekly' ? 'good' : ''}">${p.schedule_type === 'weekly' ? 'All Days (Weekly)' : 'Today'}</span>
          <span>Reminder at ${escapeHtml(p.reminder_12h)}</span>
        </div>
      `;
      main.append(cb, info);

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'del';
      del.style.cssText = 'background:none;border:0;color:var(--err);cursor:pointer;font-size:.82rem';
      del.textContent = 'Delete';
      del.onclick = async () => {
        const ok = await confirmModal({
          title: 'Delete study plan?',
          message: `Remove "${p.title}" (${p.time_12h}) from your schedule?`,
          confirmText: 'Delete',
          danger: true,
        });
        if (!ok) return;
        try {
          await api(`/api/study-planner/${p.id}`, 'DELETE');
          toast('Study plan removed.', 'success');
          loadStudyPlans();
        } catch (err) {
          toast(err.message, 'error');
        }
      };
      row.append(main, del);
      list.appendChild(row);
    });
  } catch (err) {
    toast(err.message, 'error');
  }
}

if ($('studyForm')) {
  $('studyForm').onsubmit = async e => {
    e.preventDefault();
    const btn = $('stSaveBtn');
    btn.disabled = true;
    try {
      const payload = {
        title: $('stTitle').value.trim(),
        hour: Number($('stHour').value),
        minute: Number($('stMinute').value),
        meridiem: $('stMeridiem').value,
        schedule_type: $('stType').value,
      };
      const d = await api('/api/study-planner', 'POST', payload);
      $('stTitle').value = '';
      toast(`Saved! Reminder set for ${d.plan.reminder_12h} (5 min before ${d.plan.time_12h}).`, 'success');
      loadStudyPlans();
    } catch (err) {
      toast(err.message, 'error');
      if (err.data && err.data.upgrade_required) switchView('billing');
    } finally {
      btn.disabled = false;
    }
  };
}

function loadScriptOnce(src) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) return resolve();
    const s = document.createElement('script');
    s.src = src;
    s.onload = resolve;
    s.onerror = reject;
    document.head.appendChild(s);
  });
}

function playReminderChime() {
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const ctx = new AC();
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    const now = ctx.currentTime;
    [
      { freq: 659.25, start: 0, dur: 0.22 },
      { freq: 880, start: 0.2, dur: 0.32 },
    ].forEach(note => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(note.freq, now + note.start);
      gain.gain.setValueAtTime(0.001, now + note.start);
      gain.gain.exponentialRampToValueAtTime(0.18, now + note.start + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.001, now + note.start + note.dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + note.start);
      osc.stop(now + note.start + note.dur + 0.02);
    });
    setTimeout(() => { try { ctx.close(); } catch { /* ignore */ } }, 1000);
  } catch { /* ignore audio errors */ }
}

async function showSystemNotification(title, body, tag = 'pandaox-study-reminder') {
  if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return false;
  const uniqueTag = `${tag}-${Date.now()}`;
  const opts = {
    body,
    icon: '/assets/icon-192.png',
    badge: '/assets/icon-192.png',
    requireInteraction: true,
    silent: false,
    vibrate: [250, 120, 250, 120, 400],
    tag: uniqueTag,
    renotify: true,
    timestamp: Date.now(),
    data: { url: '/' },
  };
  try {
    const reg = S.swReg || ('serviceWorker' in navigator ? await navigator.serviceWorker.ready : null);
    if (reg && typeof reg.showNotification === 'function') {
      await reg.showNotification(title, opts);
      return true;
    }
  } catch { /* fall back below */ }
  try {
    const n = new Notification(title, opts);
    n.onclick = () => {
      window.focus();
      switchView('study');
      n.close();
    };
    return true;
  } catch {
    return false;
  }
}

async function registerPwaServiceWorker() {
  if (!('serviceWorker' in navigator)) return;
  try {
    S.swReg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    navigator.serviceWorker.addEventListener('message', e => {
      if (e.data && e.data.type === 'open-study-planner' && S.token) switchView('study');
    });
  } catch {
    // Non-fatal
  }
}

function isStandaloneApp() {
  return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches)
    || window.navigator.standalone === true;
}

function syncInstallButton() {
  const btn = $('installAppBtn');
  const badge = $('pwaInstallBadge');
  const desc = $('pwaInstallDesc');
  if (!btn || !badge || !desc) return;
  if (isStandaloneApp()) {
    badge.textContent = '✓ Installed';
    badge.className = 'pill good';
    btn.textContent = 'App Already Installed';
    btn.disabled = true;
    desc.textContent = 'You are running PANDAOX as an installed app on this device.';
  } else if (S.deferredInstallPrompt) {
    badge.textContent = 'Ready to Install';
    badge.className = 'pill good';
    btn.textContent = 'Install App';
    btn.disabled = false;
    desc.textContent = 'Add PANDAOX directly to your phone home screen or laptop dock with one tap.';
  } else {
    badge.textContent = 'Web App';
    badge.className = 'pill';
    btn.textContent = 'Install App';
    btn.disabled = false;
    desc.textContent = 'Install PANDAOX on your mobile home screen or laptop dock to use it like a native app.';
  }
}

window.addEventListener('beforeinstallprompt', e => {
  e.preventDefault();
  S.deferredInstallPrompt = e;
  syncInstallButton();
});

window.addEventListener('appinstalled', () => {
  S.deferredInstallPrompt = null;
  syncInstallButton();
  toast('PANDAOX app installed successfully!', 'success');
});

async function handleInstallApp() {
  if (isStandaloneApp()) {
    toast('PANDAOX is already installed on this device.', 'info');
    return;
  }
  if (S.deferredInstallPrompt) {
    S.deferredInstallPrompt.prompt();
    const { outcome } = await S.deferredInstallPrompt.userChoice;
    S.deferredInstallPrompt = null;
    syncInstallButton();
    if (outcome === 'accepted') toast('Installing PANDAOX to your device…', 'success');
    return;
  }
  const isIOS = /iPhone|iPad|iPod/i.test(navigator.userAgent);
  const message = isIOS
    ? 'In Safari on iPhone/iPad: tap the Share button (□↑) at the bottom, then choose "Add to Home Screen".'
    : 'In Chrome/Edge: open the browser menu (⋮) in the top-right corner and select "Install PANDAOX" or "Add to Home screen".';
  await confirmModal({
    title: 'Install PANDAOX App',
    message,
    confirmText: 'Got it',
    cancelText: 'Close',
  });
}
if ($('installAppBtn')) $('installAppBtn').onclick = handleInstallApp;

async function toggleStudyNotifications() {
  if (isNotificationsEnabled()) {
    localStorage.setItem('pandaox_notify_disabled', '1');
    const savedTok = localStorage.getItem('pandaox_fcm_token') || '';
    try {
      await api('/api/study-planner/fcm-token', 'DELETE', { token: savedTok });
    } catch { /* ignore */ }
    localStorage.removeItem('pandaox_fcm_token');
    syncNotifyUI(false, false);
    toast('Notifications disabled.', 'info');
    return;
  }

  if (typeof Notification === 'undefined') {
    toast('This browser does not support OS notifications.', 'error');
    return;
  }
  const perm = await Notification.requestPermission();
  if (perm !== 'granted') {
    toast('Notification permission was denied. Allow notifications in your browser settings to enable alerts.', 'error');
    return;
  }
  localStorage.removeItem('pandaox_notify_disabled');

  const { fcmReady, serverPushReady } = await ensureFcmTokenRegistered();
  syncNotifyUI(serverPushReady, fcmReady);
  toast(
    serverPushReady && fcmReady
      ? 'Background home-screen notifications enabled!'
      : 'Notifications enabled!',
    'success'
  );
  loadStudyPlans();
}
if ($('enablePushBtn')) $('enablePushBtn').onclick = toggleStudyNotifications;

async function checkStudyReminders() {
  if (!S.token || !isNotificationsEnabled()) return;
  try {
    const d = await api('/api/study-planner/check-reminders', 'POST');
    for (const r of (d.reminders || [])) {
      toast(r.body, 'info');
      playReminderChime();
      await showSystemNotification(r.title, r.body, 'pandaox-study-' + r.id);
    }
  } catch {
    // Non-critical background poll
  }
}

function startStudyReminderPoller() {
  if (S.studyTimer) clearInterval(S.studyTimer);
  checkStudyReminders();
  S.studyTimer = setInterval(checkStudyReminders, 20000);
}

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
        : `Today's conversations: ${acc.used_today} / ${acc.daily_limit} (${acc.remaining_today} left) · Resets at 12:00 AM`;
      banner.append(left, right);
      renderUsageBar(acc.used_today, acc.daily_limit, !!acc.is_unlimited);
    }

    const grid = $('billingPlans');
    grid.innerHTML = '';
    (d.plans || []).forEach(p => {
      const isCurrent = acc && acc.plan_slug === p.slug;
      const card = document.createElement('div');
      card.className = 'plan-card' + (isCurrent ? ' current' : '');
      const priceStr = Number(p.price) === 0 ? 'Free' : fmtMoney(p.price, p.currency);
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

/* ---------- Smart Career Path Knowledge Advisor (AI-generated, Admin controls limit) ---------- */
async function loadCareers() {
  if (typeof window.refreshStudioQuotas === 'function') {
    window.refreshStudioQuotas();
  }
}

document.querySelectorAll('#cRoleSuggestions .skill-chip').forEach(btn => {
  btn.onclick = () => {
    $('cCustomRole').value = btn.dataset.role || btn.textContent;
  };
});

async function runCareerAnalysis(generateRoadmap) {
  const customRole = $('cCustomRole').value.trim();
  if (!customRole) {
    toast('Please enter your target career role (e.g., Data Scientist, Cloud Engineer).', 'error');
    return;
  }
  const skills = $('cExtraSkills').value.split(',').map(s => s.trim()).filter(Boolean);
  const btn = generateRoadmap ? $('cAiPlanBtn') : $('cAnalyzeBtn');
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = generateRoadmap ? 'Building roadmap…' : 'Analyzing role & skills…';

  try {
    const d = await api('/api/careers/analyze', 'POST', {
      custom_role: customRole,
      skills,
      generate_roadmap: generateRoadmap,
    });
    if (typeof window.refreshStudioQuotas === 'function') window.refreshStudioQuotas();
    const out = $('cResult');
    out.hidden = false;
    out.innerHTML = '';

    const exportCareerDoc = async fmt => {
      const btnId = fmt === 'pdf' ? 'cExportPdfBtn' : 'cExportDocxBtn';
      const ebtn = $(btnId);
      if (ebtn) ebtn.disabled = true;
      try {
        const res = await fetch(API_BASE + '/api/studio/career/export', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token },
          body: JSON.stringify({
            format: fmt,
            role_title: d.role_title,
            category: d.category,
            description: d.description,
            required_skills: d.required_skills,
            matched_skills: d.matched_skills,
            missing_skills: d.missing_skills,
            match_percent: d.match_percent,
            roadmap: d.roadmap,
            projects: d.projects,
            ai_roadmap: d.ai_roadmap || '',
          }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.error || 'Export failed.');
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${(d.role_title || 'Career_Roadmap').replace(/[^a-zA-Z0-9_\- ]+/g, '').trim().replace(/\s+/g, '_')}_Career_Roadmap.${fmt}`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1500);
        toast(`Exported colorful roadmap as .${fmt.toUpperCase()}!`, 'success');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        if (ebtn) ebtn.disabled = false;
      }
    };

    const summary = document.createElement('div');
    summary.className = 'card-panel';
    summary.innerHTML = `
      <div class="panel-bar" style="flex-wrap:wrap;gap:.6rem">
        <div class="match-header" style="margin:0">
          ${d.required_skills.length ? `<div class="match-score">${d.match_percent}%</div>` : ''}
          <div>
            <h3 style="margin:0">${escapeHtml(d.role_title)}</h3>
            <p class="muted small" style="margin:.2rem 0 0">${escapeHtml(d.category || '')} ${d.required_skills.length ? `· ${d.matched_skills.length} of ${d.required_skills.length} core skills matched` : ''}</p>
          </div>
        </div>
        <div class="btn-row">
          <button type="button" class="btn primary sm" id="cExportDocxBtn">Export DOCX</button>
          <button type="button" class="btn sm" id="cExportPdfBtn">Export PDF</button>
        </div>
      </div>
      ${d.matched_skills.length ? `<div><strong class="small">Skills You Already Have</strong><div class="skill-chips" style="margin-top:.35rem">${d.matched_skills.map(s => `<span class="skill-chip have">${escapeHtml(s)}</span>`).join('')}</div></div>` : ''}
      ${d.missing_skills.length ? `<div><strong class="small">Skill Gaps to Learn Next</strong><div class="skill-chips" style="margin-top:.35rem">${d.missing_skills.map(s => `<span class="skill-chip gap">${escapeHtml(s)}</span>`).join('')}</div></div>` : ''}
      ${d.roadmap.length ? `<div><strong class="small">Core Learning Roadmap</strong><ol class="roadmap-list" style="margin-top:.35rem">${d.roadmap.map(r => `<li>${escapeHtml(r)}</li>`).join('')}</ol></div>` : ''}
      ${d.projects.length ? `<div><strong class="small">Recommended Projects</strong><ul class="roadmap-list" style="margin-top:.35rem">${d.projects.map(p => `<li>${escapeHtml(p)}</li>`).join('')}</ul></div>` : ''}
    `;
    out.appendChild(summary);
    summary.querySelector('#cExportDocxBtn').onclick = () => exportCareerDoc('docx');
    summary.querySelector('#cExportPdfBtn').onclick = () => exportCareerDoc('pdf');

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
    if (!chats.length) {
      const emptyNote = document.createElement('div');
      emptyNote.className = 'muted small';
      emptyNote.style.padding = '.3rem .5rem';
      emptyNote.textContent = 'No conversations yet.';
      list.appendChild(emptyNote);
      return;
    }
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
    d.messages.forEach(m => addMessage(m.role, m.content, m.image_url || ''));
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
  let source = String(md || '');

  // Protect code blocks and inline code so math regex never touches code.
  const codeStore = [];
  source = source.replace(/(```[\s\S]*?```|`[^`\n]+`)/g, match => {
    const token = `PANDAOXCODE${codeStore.length}TOKEN`;
    codeStore.push(match);
    return token;
  });

  // Extract display & inline LaTeX math BEFORE marked.parse mangles backslashes/underscores.
  const mathStore = [];
  const stashMath = (expr, display) => {
    const token = `PANDAOXMATH${mathStore.length}TOKEN`;
    mathStore.push({ expr: expr.trim(), display });
    return token;
  };
  source = source.replace(/\$\$([\s\S]+?)\$\$/g, (_, e) => stashMath(e, true));
  source = source.replace(/\\\[([\s\S]+?)\\\]/g, (_, e) => stashMath(e, true));
  source = source.replace(/\\\(([\s\S]+?)\\\)/g, (_, e) => stashMath(e, false));
  // Inline $...$ (closing $ must follow a non-space char, so prices like "$5 and $10" stay untouched)
  source = source.replace(/(^|[^\\$])\$([^\s$](?:[^$\n]*?[^\s$])?)\$(?!\d)/g, (full, prefix, e) => {
    return prefix + stashMath(e, false);
  });

  // Restore code tokens before Markdown parsing
  source = source.replace(/PANDAOXCODE(\d+)TOKEN/g, (_, i) => codeStore[Number(i)]);

  const wrap = document.createElement('div');
  wrap.innerHTML = DOMPurify.sanitize(marked.parse(source), { ADD_ATTR: ['target', 'rel'] });

  // Render stashed math tokens cleanly via KaTeX
  if (mathStore.length) {
    wrap.innerHTML = wrap.innerHTML.replace(/PANDAOXMATH(\d+)TOKEN/g, (_, i) => {
      const item = mathStore[Number(i)];
      if (!item) return '';
      if (window.katex && typeof window.katex.renderToString === 'function') {
        try {
          return window.katex.renderToString(item.expr, {
            displayMode: item.display,
            throwOnError: false,
            strict: false,
          });
        } catch {
          return escapeHtml(item.expr);
        }
      }
      return escapeHtml(item.expr);
    });
  }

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

function addMessage(role, text, imageUrl = '') {
  emptyEl.hidden = true;
  if (emptyEl.parentNode === $('messages')) $('messages').removeChild(emptyEl);
  const m = document.createElement('article');
  m.className = 'msg ' + role;
  m.dataset.role = role;
  m.dataset.rawText = text || '';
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
  if (imageUrl) {
    const img = document.createElement('img');
    img.src = imageUrl;
    img.alt = role === 'user' ? 'Uploaded image' : 'Generated image';
    img.className = 'msg-img';
    body.append(img);
  }
  if (role === 'user') {
    if (text) {
      const span = document.createElement('div');
      span.textContent = text;
      body.append(span);
    }
  } else if (text) {
    body.append(render(text));
  }
  if (role === 'assistant' && imageUrl) {
    const dl = document.createElement('a');
    dl.href = imageUrl;
    dl.download = 'pandaox-image.png';
    dl.className = 'img-download';
    dl.textContent = 'Download image';
    body.append(dl);
  }
  if (role === 'assistant' && text) {
    const actions = document.createElement('div');
    actions.className = 'msg-actions';
    const convBtn = document.createElement('button');
    convBtn.type = 'button';
    convBtn.className = 'convert-qa-btn';
    convBtn.textContent = 'Convert to Document';
    convBtn.onclick = () => {
      if (typeof window.openQaConvertModal === 'function') {
        window.openQaConvertModal(m);
      }
    };
    actions.append(convBtn);
    body.append(actions);
    if ($('convertChatQaBtn') && S.view === 'chat' && (!S.features || S.features.qa_convert_enabled !== false)) {
      $('convertChatQaBtn').hidden = false;
    }
  }
  m.append(who, body); $('messages').append(m); scrollDown(); return body;
}
function scrollDown() {
  const el = $('messages');
  if (!el) return;
  requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; });
}

/* ---------- Image Upload Helper ---------- */
function clearAttachedImage() {
  S.pendingImage = null;
  if ($('imageFile')) $('imageFile').value = '';
  if ($('attachPreview')) $('attachPreview').hidden = true;
}

if ($('attachBtn')) $('attachBtn').onclick = () => $('imageFile').click();
if ($('attachClear')) $('attachClear').onclick = clearAttachedImage;
if ($('mode')) $('mode').onchange = syncComposerState;
if ($('imageFile')) {
  $('imageFile').onchange = e => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    if (!/^image\/(jpeg|png|webp|gif)$/i.test(file.type)) {
      toast('Please choose a JPG, PNG, WebP, or GIF image.', 'error');
      clearAttachedImage();
      return;
    }
    if (file.size > 4 * 1024 * 1024) {
      toast('Please choose an image smaller than 4 MB.', 'error');
      clearAttachedImage();
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = String(reader.result || '');
      const comma = dataUrl.indexOf(',');
      const rawB64 = comma >= 0 ? dataUrl.slice(comma + 1) : '';
      S.pendingImage = { mime_type: file.type, data: rawB64, data_url: dataUrl, name: file.name };
      $('attachThumb').src = dataUrl;
      $('attachName').textContent = file.name;
      $('attachPreview').hidden = false;
      $('input').focus();
    };
    reader.readAsDataURL(file);
  };
}

/* ---------- Sending ---------- */
async function send(text) {
  const mode = $('mode').value;
  const attached = S.pendingImage;
  text = (text || $('input').value).trim();
  if ((!text && !attached) || S.busy) return;
  if (S.limitLocked) {
    toast($('input').placeholder || 'Limit reached.', 'error');
    return;
  }
  if (S.view !== 'chat') switchView('chat');
  S.busy = true; $('send').disabled = true;
  if ($('attachBtn')) $('attachBtn').disabled = true;
  $('input').value = ''; autosize();
  clearAttachedImage();

  if (mode === 'image' && !attached) {
    addMessage('user', `Generate image: ${text}`);
    const pending = addMessage('assistant', '');
    pending.innerHTML = '<span class="dots"><span></span><span></span><span></span></span>';
    try {
      const d = await api('/api/image', 'POST', { chat_id: S.chatId, prompt: text });
      const firstTurn = !S.chatId;
      S.chatId = d.chat_id;
      S.chatUserTurns += 1;
      pending.innerHTML = '';
      if (d.image_url) {
        const img = document.createElement('img');
        img.src = d.image_url;
        img.alt = text;
        img.className = 'msg-img';
        pending.append(img);
      }
      if (d.reply) pending.append(render(d.reply));
      if (d.image_url) {
        const dl = document.createElement('a');
        dl.href = d.image_url;
        dl.download = 'pandaox-image.png';
        dl.className = 'img-download';
        dl.textContent = 'Download image';
        pending.append(dl);
      }
      if (d.title) $('chatTitle').textContent = d.title;
      if (typeof d.used_today === 'number' && typeof d.daily_limit === 'number') {
        renderUsageBar(d.used_today, d.daily_limit, !!d.is_unlimited);
      }
      if (firstTurn) loadChats();
      scrollDown();
    } catch (err) {
      pending.textContent = err.message;
      toast(err.message, 'error');
    } finally {
      S.busy = false;
      syncComposerState();
      if (!S.limitLocked) $('input').focus();
    }
    return;
  }

  const displayText = text || 'Analyze this image';
  addMessage('user', displayText, attached ? attached.data_url : '');
  const pending = addMessage('assistant', '');
  pending.innerHTML = '<span class="dots"><span></span><span></span><span></span></span>';
  try {
    const payload = { chat_id: S.chatId, message: text, mode };
    if (attached) payload.image = { mime_type: attached.mime_type, data: attached.data };
    const d = await api('/api/chat', 'POST', payload);
    const firstTurn = !S.chatId;
    S.chatId = d.chat_id;
    S.chatUserTurns += 1;
    pending.innerHTML = '';
    if (d.image_url) {
      const img = document.createElement('img');
      img.src = d.image_url;
      img.alt = displayText;
      img.className = 'msg-img';
      pending.append(img);
    }
    if (d.reply) pending.append(render(d.reply));
    if (d.image_url) {
      const dl = document.createElement('a');
      dl.href = d.image_url;
      dl.download = 'pandaox-image.png';
      dl.className = 'img-download';
      dl.textContent = 'Download image';
      pending.append(dl);
    }
    scrollDown();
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

/* ---------- Initial Logo Construction Intro (4s, preloads DB + Google OAuth) ---------- */
function runLogoIntro(readyPromise) {
  const el = $('logoIntro');
  if (!el) return;
  let closed = false;
  const closeIntro = () => {
    if (closed) return;
    closed = true;
    clearTimeout(hardTimer);
    el.classList.add('hide');
    setTimeout(() => {
      el.hidden = true;
      el.remove();
    }, 580);
  };

  const minTimer = new Promise(resolve => setTimeout(resolve, 4000));
  const hardTimer = setTimeout(closeIntro, 5500);
  Promise.all([minTimer, Promise.resolve(readyPromise).catch(() => {})]).then(closeIntro);
}

/* ---------- Boot ---------- */
(async () => {
  registerPwaServiceWorker();
  syncInstallButton();
  let viewShown = false;
  const ensureVisibleView = () => {
    if (viewShown) return;
    if ($('app').hidden && $('auth').hidden) showAuth();
  };
  const fallbackShowTimer = setTimeout(ensureVisibleView, 4200);

  // Preload Google OAuth config, feature flags, and session during the 4s logo construction intro
  const preload = (async () => {
    await Promise.allSettled([initAuthConfig(), loadFeatures()]);
    if (!S.token) {
      viewShown = true;
      clearTimeout(fallbackShowTimer);
      showAuth();
      return;
    }
    try {
      const d = await api('/api/auth/me');
      viewShown = true;
      clearTimeout(fallbackShowTimer);
      showApp(d.user);
    } catch {
      viewShown = true;
      clearTimeout(fallbackShowTimer);
      showAuth();
    }
  })();

  runLogoIntro(preload);
  startRealtimeSync();
  await preload;
})();
