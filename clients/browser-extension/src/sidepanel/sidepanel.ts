/**
 * Side panel (Chrome) / sidebar (Firefox): ask the whole library or one notebook
 * via POST /api/clients/ask, render the Markdown answer safely with numbered
 * citation links, and keep a short history in extension storage.
 */
import { ApiError, ask, listNotebooks, type Connection, type Notebook } from "../lib/api";
import { applyI18n, ext, t } from "../lib/ext";
import { renderAnswer, el } from "../lib/render";
import {
  clearHistory,
  getHistory,
  getSettings,
  openOptions,
  pushHistory,
  requireConnection,
  setSettings,
  type HistoryEntry,
} from "../lib/settings";
import { $, fillNotebookSelect } from "../lib/ui";

const scopeSelect = $<HTMLSelectElement>("scope");
const historyEl = $("history");
const emptyEl = $("empty");
const form = $<HTMLFormElement>("ask-form");
const questionEl = $<HTMLTextAreaElement>("question");
const askBtn = $<HTMLButtonElement>("ask");
const stopBtn = $<HTMLButtonElement>("stop");
const progressEl = $("progress");

let conn: Connection | null = null;
let notebooks: Notebook[] = [];
let inflight: AbortController | null = null;

function scopeLabel(): string {
  if (scopeSelect.value === "library") return t("wholeLibrary", "Whole library");
  const nb = notebooks.find((n) => n.id === scopeSelect.value);
  return nb?.name || scopeSelect.value;
}

function renderEntry(entry: HistoryEntry): HTMLElement {
  const card = el("article", { class: "qa" });
  const q = el("div", { class: "question" }, [el("span", { class: "scope-tag" }, [entry.scopeLabel]), entry.question]);
  card.append(q);
  if (entry.error) {
    card.append(el("div", { class: "status status-error" }, [entry.error]));
  } else if (entry.response) {
    const rendered = renderAnswer(entry.server, entry.response);
    card.append(rendered.node);
    const copy = el("button", { type: "button", class: "link-button copy" }, [t("copy", "Copy")]);
    copy.addEventListener("click", () => {
      void navigator.clipboard.writeText(rendered.plainText).then(() => {
        copy.textContent = t("copied", "Copied");
        setTimeout(() => (copy.textContent = t("copy", "Copy")), 1500);
      });
    });
    card.append(el("div", { class: "card-actions" }, [copy]));
  }
  return card;
}

async function renderHistory(): Promise<void> {
  const list = await getHistory();
  historyEl.replaceChildren(emptyEl);
  emptyEl.hidden = list.length > 0;
  for (const entry of list) historyEl.append(renderEntry(entry));
  historyEl.scrollTop = historyEl.scrollHeight;
}

async function loadNotebooks(): Promise<void> {
  if (!conn) return;
  scopeSelect.disabled = true;
  try {
    notebooks = await listNotebooks(conn);
    const settings = await getSettings();
    fillNotebookSelect(scopeSelect, notebooks, settings.chatScope, {
      value: "library",
      label: t("wholeLibrary", "Whole library"),
    });
  } catch (err) {
    progressEl.textContent = (err as Error).message;
  } finally {
    scopeSelect.disabled = false;
  }
}

function setBusy(on: boolean): void {
  askBtn.disabled = on;
  stopBtn.hidden = !on;
  questionEl.readOnly = on;
  scopeSelect.disabled = on;
}

async function submit(): Promise<void> {
  if (!conn || inflight) return;
  const question = questionEl.value.trim();
  if (!question) return;
  const scope = scopeSelect.value;
  const label = scopeLabel();
  const controller = new AbortController();
  inflight = controller;
  setBusy(true);

  const pending = el("article", { class: "qa pending" }, [
    el("div", { class: "question" }, [el("span", { class: "scope-tag" }, [label]), question]),
  ]);
  emptyEl.hidden = true;
  historyEl.append(pending);
  historyEl.scrollTop = historyEl.scrollHeight;

  const started = Date.now();
  const tick = () => {
    const secs = String(Math.round((Date.now() - started) / 1000));
    progressEl.textContent = t("thinking", "Thinking… $1 s", secs);
  };
  tick();
  const timer = setInterval(tick, 1000);

  const entry: HistoryEntry = {
    id: `${started}`,
    at: new Date(started).toISOString(),
    question,
    scopeLabel: label,
    server: conn.base,
  };
  let cancelled = false;
  try {
    entry.response = await ask(conn, question, scope === "library" ? [] : [scope], { signal: controller.signal });
    questionEl.value = "";
  } catch (err) {
    cancelled = err instanceof ApiError && err.kind === "aborted";
    entry.error = (err as Error).message;
  } finally {
    clearInterval(timer);
    progressEl.textContent = "";
    inflight = null;
    setBusy(false);
  }
  pending.remove();
  if (!cancelled) {
    await pushHistory(entry);
  }
  await renderHistory();
  questionEl.focus();
}

async function init(): Promise<void> {
  applyI18n();
  $("settings").addEventListener("click", openOptions);
  $("open-settings").addEventListener("click", openOptions);
  $("reload").addEventListener("click", () => void loadNotebooks());
  scopeSelect.addEventListener("change", () => void setSettings({ chatScope: scopeSelect.value }));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    void submit();
  });
  questionEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      void submit();
    }
  });
  stopBtn.addEventListener("click", () => inflight?.abort());
  $("clear").addEventListener("click", () => {
    void clearHistory().then(renderHistory);
  });

  // Re-check when the settings change (e.g. saved in the options tab meanwhile).
  ext.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && (changes.serverUrl || changes.accessKey)) void connect();
  });

  await renderHistory();
  await connect();
}

async function connect(): Promise<void> {
  try {
    conn = await requireConnection();
    $("setup").hidden = true;
    askBtn.disabled = false;
    await loadNotebooks();
  } catch (err) {
    conn = null;
    $("setup-message").textContent = (err as Error).message;
    $("setup").hidden = false;
    askBtn.disabled = true;
  }
}

void init();
