const API_BASE = 'http://127.0.0.1:8080';

const state = {
  currentContext: null,
  currentEmail: null,
  currentDraft: null,
};

const el = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed: ${response.status}`);
  }
  const type = response.headers.get('content-type') || '';
  return type.includes('application/json') ? response.json() : response.text();
}

function setStatus(message, isError = false) {
  const node = el('status');
  node.textContent = message || '';
  node.style.color = isError ? 'var(--warn)' : 'var(--accent)';
}

function escapeHtml(text) {
  return String(text || '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function normalize(text) {
  return String(text || '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .replace(/[“”]/g, '"')
    .replace(/[’]/g, "'")
    .trim();
}

function renderAssistant(payload) {
  const email = payload.email;
  const summary = payload.summary || {};
  state.currentEmail = email;
  state.currentDraft = payload.draft;

  el('email-subject').textContent = email.subject;
  el('email-from').textContent = `${email.sender} -> ${(email.recipients || []).join(', ')}`;
  el('email-summary').textContent = summary.summary || email.snippet || 'No summary generated.';
  el('draft-subject').value = payload.draft?.subject || `Re: ${email.subject}`;
  el('draft-body').value = payload.draft?.reply_text || '';
  el('style-guide').textContent = JSON.stringify(payload.style_guide || {}, null, 2);
  el('thread-pill').textContent = `Current message: ${email.subject}`;

  const actionItems = Array.isArray(summary.action_items) ? summary.action_items : [];
  el('action-items').innerHTML = actionItems.length
    ? actionItems.map((item) => `<div class="action-item">${escapeHtml(item)}</div>`).join('')
    : '<div class="action-item">No explicit asks detected.</div>';

  setStatus(payload.cached ? 'Loaded cached summary and draft.' : 'Generated fresh summary and draft.');
}

async function loadHealth() {
  const health = await api('/health');
  el('provider-pill').textContent = `Provider: ${health.gmail_provider} | LLM: ${health.llm_base_url}`;
}

async function resolveEmailFromContext(context) {
  if (!context?.subject) {
    return null;
  }

  const normalizedSubject = normalize(context.subject);
  const normalizedSender = normalize(context.sender);
  const emails = await api('/emails?limit=100');

  let match = emails.find((email) => normalize(email.subject) === normalizedSubject && normalizedSender && normalize(email.sender).includes(normalizedSender));
  if (!match) {
    match = emails.find((email) => normalize(email.subject) === normalizedSubject);
  }
  if (!match && normalizedSender) {
    match = emails.find((email) => normalize(email.sender).includes(normalizedSender));
  }
  return match || null;
}

async function refreshCurrentThread(force = false) {
  const context = state.currentContext;
  if (!context?.subject) {
    el('thread-pill').textContent = 'Current message: waiting';
    el('email-summary').textContent = 'Open a Gmail thread to generate a summary and draft.';
    return;
  }

  setStatus(force ? 'Refreshing current message...' : 'Resolving current Gmail message...');
  const match = await resolveEmailFromContext(context);
  if (!match) {
    el('thread-pill').textContent = `Current message: ${context.subject}`;
    setStatus('Could not match the open Gmail message to the cached inbox yet.', true);
    return;
  }

  const payload = await api(`/emails/${match.id}/draft`, { method: 'POST' });
  renderAssistant(payload);
}

async function loadStoredContext() {
  const data = await chrome.storage.local.get(['emailAgentCurrentContext']);
  const nextContext = data.emailAgentCurrentContext || null;
  const nextSerialized = JSON.stringify(nextContext || {});
  const currentSerialized = JSON.stringify(state.currentContext || {});
  if (nextContext && nextSerialized !== currentSerialized) {
    state.currentContext = nextContext;
    await refreshCurrentThread();
  }
}

async function refineDraft() {
  if (!state.currentEmail) {
    setStatus('Open a Gmail thread first.', true);
    return;
  }
  const instruction = el('refine-input').value.trim();
  if (!instruction) {
    setStatus('Enter a refine instruction first.', true);
    return;
  }
  setStatus('Refining draft...');
  const data = await api(`/emails/${state.currentEmail.id}/refine`, {
    method: 'POST',
    body: JSON.stringify({
      draft: el('draft-body').value,
      instruction,
    }),
  });
  state.currentDraft = data.draft;
  el('draft-subject').value = data.draft.subject;
  el('draft-body').value = data.draft.reply_text;
  setStatus('Draft refined.');
}

async function saveDraft() {
  if (!state.currentEmail) {
    setStatus('Open a Gmail thread first.', true);
    return;
  }
  setStatus('Saving draft...');
  const data = await api(`/emails/${state.currentEmail.id}/save`, {
    method: 'POST',
    body: JSON.stringify({
      subject: el('draft-subject').value,
      body_text: el('draft-body').value,
      to: [state.currentEmail.sender],
      thread_id: state.currentEmail.thread_id,
      in_reply_to: state.currentEmail.message_id_header,
      references: state.currentEmail.references,
    }),
  });
  setStatus(`Draft saved as ${data.result.id || 'draft'} and reply memory updated.`);
}

function openInGmail() {
  if (!state.currentContext?.url) {
    setStatus('Open a Gmail thread first.', true);
    return;
  }
  window.open(state.currentContext.url, '_blank', 'noopener');
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local' || !changes.emailAgentCurrentContext) {
    return;
  }
  const nextContext = changes.emailAgentCurrentContext.newValue || null;
  const nextSerialized = JSON.stringify(nextContext || {});
  const currentSerialized = JSON.stringify(state.currentContext || {});
  if (nextSerialized === currentSerialized) {
    return;
  }
  state.currentContext = nextContext;
  refreshCurrentThread().catch((error) => setStatus(error.message, true));
});

el('refresh-btn').addEventListener('click', () => refreshCurrentThread(true).catch((error) => setStatus(error.message, true)));
el('refine-btn').addEventListener('click', () => refineDraft().catch((error) => setStatus(error.message, true)));
el('save-btn').addEventListener('click', () => saveDraft().catch((error) => setStatus(error.message, true)));
el('open-gmail-btn').addEventListener('click', openInGmail);

(async function init() {
  try {
    await loadHealth();
    await loadStoredContext();
    if (!state.currentContext?.subject) {
      setStatus('Open a Gmail thread and the sidebar will follow it.');
    }
  } catch (error) {
    setStatus(error.message, true);
  }
})();
