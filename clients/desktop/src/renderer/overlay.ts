// Overlay page logic. Talks to the main process only through window.onOverlay.
// Untrusted text (answers, titles, clipboard) is rendered with DOM APIs only.

import { buildCitationView, parseBlocks, parseInline, type CitationView, type Inline } from '../shared/citations';
import type { AskResponse, ClipboardContent, Notebook, OverlayMode } from '../shared/types';
import { byId, clear, h, setStatus } from './dom';

const bridge = window.onOverlay;

const el = {
  tabAsk: byId<HTMLButtonElement>('tab-ask'),
  tabCapture: byId<HTMLButtonElement>('tab-capture'),
  panelAsk: byId('panel-ask'),
  panelCapture: byId('panel-capture'),
  notConfigured: byId('not-configured'),
  question: byId<HTMLTextAreaElement>('question'),
  askForm: byId<HTMLFormElement>('ask-form'),
  askScope: byId<HTMLSelectElement>('ask-scope'),
  askBtn: byId<HTMLButtonElement>('ask-btn'),
  askStatus: byId('ask-status'),
  answer: byId('answer'),
  clipKind: byId('clip-kind'),
  clipContent: byId<HTMLTextAreaElement>('clip-content'),
  clipTitle: byId<HTMLInputElement>('clip-title'),
  clipRefresh: byId<HTMLButtonElement>('clip-refresh'),
  captureNotebook: byId<HTMLSelectElement>('capture-notebook'),
  captureBtn: byId<HTMLButtonElement>('capture-btn'),
  captureStatus: byId('capture-status'),
  hint: byId('hint'),
};

let mode: OverlayMode = 'ask';
let configured = false;
let serverUrl = '';
let lastNotebookId: string | null = null;
let notebooks: Notebook[] = [];
let notebooksLoadedAt = 0;
let askSeq = 0;
let askTimer: number | null = null;
let clip: ClipboardContent | null = null;
let capturing = false;

// ---- tabs -----------------------------------------------------------------

function setMode(next: OverlayMode): void {
  mode = next;
  const ask = next === 'ask';
  el.tabAsk.setAttribute('aria-selected', String(ask));
  el.tabCapture.setAttribute('aria-selected', String(!ask));
  el.panelAsk.hidden = !configured || !ask;
  el.panelCapture.hidden = !configured || ask;
  el.notConfigured.hidden = configured;
  el.hint.textContent = ask
    ? 'Esc hides · Enter asks · Shift+Enter new line'
    : 'Esc hides · the clipboard is read when this tab opens';
  if (!configured) return;
  if (ask) {
    el.question.focus();
    el.question.select();
  } else {
    void readClipboard();
  }
}

// ---- notebooks --------------------------------------------------------------

function fillSelect(select: HTMLSelectElement, includeLibrary: boolean, selected: string | null): void {
  const previous = select.value;
  clear(select);
  if (includeLibrary) select.append(h('option', { attrs: { value: '' } }, 'Whole library'));
  else if (notebooks.length === 0) select.append(h('option', { attrs: { value: '' } }, 'No notebooks found'));
  for (const nb of notebooks) select.append(h('option', { attrs: { value: nb.id } }, nb.name || nb.id));
  const want = previous || selected || '';
  if ([...select.options].some((o) => o.value === want)) select.value = want;
}

let notebooksInFlight: Promise<void> | null = null;

function loadNotebooks(force = false): Promise<void> {
  if (!force && Date.now() - notebooksLoadedAt < 60_000 && notebooks.length) return Promise.resolve();
  notebooksInFlight ??= fetchNotebooks().finally(() => {
    notebooksInFlight = null;
  });
  return notebooksInFlight;
}

async function fetchNotebooks(): Promise<void> {
  const r = await bridge.listNotebooks();
  if (!r.ok) {
    const target = mode === 'ask' ? el.askStatus : el.captureStatus;
    setStatus(target, `Could not load notebooks: ${r.error.message}`, 'error');
    return;
  }
  notebooks = r.data;
  notebooksLoadedAt = Date.now();
  fillSelect(el.askScope, true, null);
  fillSelect(el.captureNotebook, false, lastNotebookId);
}

// ---- ask --------------------------------------------------------------------

function stopTimer(): void {
  if (askTimer !== null) window.clearInterval(askTimer);
  askTimer = null;
}

function citeLink(n: number, webPath: string | null, title: string): HTMLElement {
  const label = `[${n}]`;
  if (!webPath) return h('sup', { class: 'cite', title }, label);
  const a = h('a', { class: 'cite', title, attrs: { href: '#', role: 'link' } }, label);
  a.addEventListener('click', (e) => {
    e.preventDefault();
    void bridge.openWebPath(webPath);
  });
  return h('sup', {}, a);
}

function renderInline(parts: Inline[], view: CitationView): Node[] {
  return parts.map((p) => {
    switch (p.type) {
      case 'text':
        return document.createTextNode(p.text);
      case 'strong':
        return h('strong', {}, p.text);
      case 'em':
        return h('em', {}, p.text);
      case 'code':
        return h('code', {}, p.text);
      case 'link': {
        const a = h('a', { title: p.href, attrs: { href: '#' } }, p.text);
        a.addEventListener('click', (e) => {
          e.preventDefault();
          void bridge.openExternal(p.href);
        });
        return a;
      }
      case 'cite': {
        const c = view.byRef.get(p.ref);
        return citeLink(p.n, p.webPath, c?.title ?? p.ref);
      }
    }
  });
}

function renderAnswer(res: AskResponse): void {
  clear(el.answer);
  const view = buildCitationView(res.answer, res.citations);
  for (const block of parseBlocks(res.answer)) {
    switch (block.type) {
      case 'heading':
        el.answer.append(h(block.level <= 2 ? 'h3' : 'h4', {}, ...renderInline(parseInline(block.text, view), view)));
        break;
      case 'paragraph':
        el.answer.append(h('p', {}, ...renderInline(parseInline(block.text, view), view)));
        break;
      case 'quote':
        el.answer.append(h('blockquote', {}, ...renderInline(parseInline(block.text, view), view)));
        break;
      case 'code':
        el.answer.append(h('pre', {}, h('code', {}, block.text)));
        break;
      case 'list': {
        const list = h(block.ordered ? 'ol' : 'ul');
        for (const item of block.items) list.append(h('li', {}, ...renderInline(parseInline(item, view), view)));
        el.answer.append(list);
        break;
      }
    }
  }
  if (!res.answer.trim()) el.answer.append(h('p', { class: 'muted' }, 'The server returned an empty answer.'));

  if (view.citations.length) {
    const list = h('ol', { class: 'citations' });
    for (const c of view.citations) {
      const title = c.webPath
        ? (() => {
            const a = h('a', { attrs: { href: '#' }, title: c.ref }, c.title);
            a.addEventListener('click', (e) => {
              e.preventDefault();
              void bridge.openWebPath(c.webPath!);
            });
            return a;
          })()
        : h('span', { title: c.ref }, c.title);
      list.append(
        h(
          'li',
          { class: c.cited ? '' : 'uncited', attrs: { value: String(c.n) } },
          h('span', { class: 'num' }, `[${c.n}] `),
          title,
          c.notebooks.length ? h('span', { class: 'muted' }, ` · ${c.notebooks.join(', ')}`) : null,
        ),
      );
    }
    el.answer.append(h('h4', { class: 'sources-title' }, 'Sources'), list);
  }
}

async function ask(): Promise<void> {
  const question = el.question.value.trim();
  if (!question) {
    el.question.focus();
    return;
  }
  const seq = ++askSeq;
  const started = Date.now();
  el.askBtn.disabled = true;
  clear(el.answer);
  setStatus(el.askStatus, 'Thinking…', 'info');
  stopTimer();
  askTimer = window.setInterval(() => {
    const s = Math.round((Date.now() - started) / 1000);
    setStatus(el.askStatus, `Thinking… ${s} s (answers can take up to two minutes)`, 'info');
  }, 1000);

  const res = await bridge.ask({ question, notebookId: el.askScope.value || null });
  if (seq !== askSeq) return;
  stopTimer();
  el.askBtn.disabled = false;
  if (!res.ok) {
    setStatus(el.askStatus, res.error.message, 'error');
    return;
  }
  const secs = Math.round((Date.now() - started) / 1000);
  const ctx = typeof res.data.context_items === 'number' ? ` · ${res.data.context_items} context items` : '';
  setStatus(el.askStatus, `Answered in ${secs} s${ctx}`, 'ok');
  renderAnswer(res.data);
}

// ---- capture ----------------------------------------------------------------

async function readClipboard(): Promise<void> {
  setStatus(el.captureStatus, '', 'info');
  clip = await bridge.readClipboard();
  el.clipContent.value = clip.content;
  el.clipContent.readOnly = clip.kind !== 'text';
  el.clipTitle.value = clip.suggestedTitle;
  el.clipKind.textContent = clip.kind === 'url' ? 'Web page URL' : clip.kind === 'text' ? 'Text' : 'Clipboard is empty';
  el.clipKind.dataset.kind = clip.kind;
  el.captureBtn.disabled = clip.kind === 'empty';
  if (clip.truncated) setStatus(el.captureStatus, 'The clipboard text was cut to 2,000,000 characters.', 'warn');
  else if (clip.kind === 'empty') setStatus(el.captureStatus, 'Copy a link or some text, then press "Read clipboard again".', 'info');
  void loadNotebooks();
}

async function capture(): Promise<void> {
  if (!clip || clip.kind === 'empty' || capturing) return;
  const notebookId = el.captureNotebook.value;
  if (!notebookId) {
    setStatus(el.captureStatus, 'Choose a notebook first.', 'error');
    return;
  }
  capturing = true;
  el.captureBtn.disabled = true;
  setStatus(el.captureStatus, 'Adding…', 'info');
  const res = await bridge.capture({
    notebookId,
    kind: clip.kind,
    content: clip.kind === 'text' ? el.clipContent.value : clip.content,
    title: el.clipTitle.value,
  });
  capturing = false;
  el.captureBtn.disabled = false;
  if (!res.ok) {
    setStatus(el.captureStatus, res.error.message, 'error');
    return;
  }
  lastNotebookId = notebookId;
  const nb = notebooks.find((n) => n.id === notebookId)?.name ?? 'the notebook';
  setStatus(el.captureStatus, `Added to ${nb}. Processing continues on the server; you will get a notification when it is done.`, 'ok');
}

// ---- wiring ------------------------------------------------------------------

async function refreshState(): Promise<void> {
  const state = await bridge.getState();
  configured = state.configured;
  lastNotebookId = state.lastNotebookId;
  if (state.serverUrl !== serverUrl) {
    // Server changed in Settings: forget the old notebook list and answer.
    serverUrl = state.serverUrl;
    notebooks = [];
    notebooksLoadedAt = 0;
    clear(el.answer);
    setStatus(el.askStatus, '', 'info');
  }
}

el.tabAsk.addEventListener('click', () => setMode('ask'));
el.tabCapture.addEventListener('click', () => setMode('capture'));
byId('btn-close').addEventListener('click', () => void bridge.hide());
byId('btn-settings').addEventListener('click', () => void bridge.openSettings());
byId('btn-configure').addEventListener('click', () => void bridge.openSettings());
el.askForm.addEventListener('submit', (e) => {
  e.preventDefault();
  void ask();
});
el.question.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    void ask();
  }
});
el.clipRefresh.addEventListener('click', () => void readClipboard());
el.captureBtn.addEventListener('click', () => void capture());

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    e.preventDefault();
    void bridge.hide();
  }
});

// Block drag-and-drop navigation of the local page.
document.addEventListener('dragover', (e) => e.preventDefault());
document.addEventListener('drop', (e) => e.preventDefault());

bridge.onShow((m) => {
  void (async () => {
    await refreshState();
    setMode(m);
    if (configured) void loadNotebooks();
  })();
});

void (async () => {
  await refreshState();
  setMode('ask');
})();
