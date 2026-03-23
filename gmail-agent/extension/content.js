(() => {
  if (window.__emailAgentInjected) {
    return;
  }
  window.__emailAgentInjected = true;

  const ROOT_ID = 'emailagent-root';
  const PANEL_ID = 'emailagent-panel';
  const TOGGLE_ID = 'emailagent-toggle';
  let lastContext = '';

  function textOf(selector) {
    const node = document.querySelector(selector);
    return node?.textContent?.trim() || '';
  }

  function extractSubject() {
    return textOf('h2.hP') || textOf('[role="main"] h2');
  }

  function extractSender() {
    const senderNode = document.querySelector('span[email]') || document.querySelector('[email]');
    if (!senderNode) {
      return '';
    }
    const email = senderNode.getAttribute('email') || '';
    const name = senderNode.textContent?.trim() || '';
    if (name && email && !name.includes(email)) {
      return `${name} <${email}>`;
    }
    return name || email;
  }

  function extractThreadToken() {
    const hash = window.location.hash || '';
    const match = hash.match(/\/([^/?#]+)$/);
    return match ? match[1] : '';
  }

  function publishThreadContext() {
    const context = {
      token: extractThreadToken(),
      subject: extractSubject(),
      sender: extractSender(),
      url: window.location.href,
    };
    const serialized = JSON.stringify(context);
    if (serialized === lastContext) {
      return;
    }
    lastContext = serialized;
    chrome.storage.local.set({ emailAgentCurrentContext: context });
  }

  function createSidebar() {
    const root = document.createElement('div');
    root.id = ROOT_ID;

    const panel = document.createElement('div');
    panel.id = PANEL_ID;
    panel.className = 'is-hidden';

    const iframe = document.createElement('iframe');
    iframe.id = 'emailagent-iframe';
    iframe.src = chrome.runtime.getURL('sidebar.html');
    iframe.title = 'EmailAgent Sidebar';
    panel.appendChild(iframe);

    const toggle = document.createElement('button');
    toggle.id = TOGGLE_ID;
    toggle.type = 'button';
    toggle.textContent = 'EmailAgent';
    toggle.addEventListener('click', () => {
      panel.classList.toggle('is-hidden');
      publishThreadContext();
    });

    root.appendChild(panel);
    root.appendChild(toggle);
    document.documentElement.appendChild(root);
  }

  function ensureSidebar() {
    if (!document.getElementById(ROOT_ID)) {
      createSidebar();
    }
    publishThreadContext();
  }

  const observer = new MutationObserver(() => ensureSidebar());
  observer.observe(document.documentElement, { childList: true, subtree: true });
  window.addEventListener('hashchange', publishThreadContext);
  window.addEventListener('popstate', publishThreadContext);
  setInterval(publishThreadContext, 1200);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', ensureSidebar, { once: true });
  } else {
    ensureSidebar();
  }
})();
