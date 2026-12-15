/**
 * Toolbar popup: save the current page (URL source) or the current selection
 * (text source) to a chosen notebook. The notebook choice is remembered and is also
 * what the context menu uses.
 */
import { capture, listNotebooks, selectionCaptureBody, truncate, type CaptureBody, type Connection, type Notebook } from "../lib/api";
import { applyI18n, ext, t } from "../lib/ext";
import { getSettings, openOptions, requireConnection, setSettings } from "../lib/settings";
import { $, fillNotebookSelect, openChatPanel, setStatus } from "../lib/ui";
import { cleanPageUrl, isCapturableUrl, webLink } from "../lib/url";

const notebookSelect = $<HTMLSelectElement>("notebook");
const titleInput = $<HTMLInputElement>("title");
const savePageBtn = $<HTMLButtonElement>("save-page");
const saveSelBtn = $<HTMLButtonElement>("save-selection");
const statusEl = $("status");
const preview = $("selection-preview");

let conn: Connection | null = null;
let notebooks: Notebook[] = [];
let tab: chrome.tabs.Tab | undefined;
let selection = "";
let windowId: number | undefined;
let busy = false;

function updateButtons(): void {
  const hasNotebook = !!notebookSelect.value && !notebookSelect.disabled;
  savePageBtn.disabled = busy || !hasNotebook || !isCapturableUrl(tab?.url);
  saveSelBtn.disabled = busy || !hasNotebook || !selection.trim();
  saveSelBtn.title = selection.trim() ? "" : t("noSelection", "No text selected on this page.");
}

async function readSelection(tabId: number): Promise<string> {
  try {
    // activeTab grants access to the current tab because the user clicked the toolbar button.
    const results = await ext.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: () => String(globalThis.getSelection?.() ?? ""),
    });
    return (results ?? [])
      .map((r) => (typeof r.result === "string" ? r.result : ""))
      .sort((a, b) => b.length - a.length)[0]
      ?.trim() ?? "";
  } catch {
    return "";
  }
}

async function loadNotebooks(): Promise<void> {
  if (!conn) return;
  notebookSelect.disabled = true;
  updateButtons();
  try {
    notebooks = await listNotebooks(conn);
    const settings = await getSettings();
    if (!notebooks.length) {
      notebookSelect.replaceChildren(new Option("No notebooks yet: create one in Open Notebook", ""));
      setStatus(statusEl, "info", "");
      return;
    }
    fillNotebookSelect(notebookSelect, notebooks, settings.lastNotebookId);
    notebookSelect.disabled = false;
    await rememberNotebook();
  } catch (err) {
    notebookSelect.replaceChildren(new Option("—", ""));
    setStatus(statusEl, "error", (err as Error).message);
  } finally {
    updateButtons();
  }
}

async function rememberNotebook(): Promise<void> {
  const id = notebookSelect.value;
  const nb = notebooks.find((n) => n.id === id);
  if (nb) await setSettings({ lastNotebookId: nb.id, lastNotebookName: nb.name || nb.id });
}

async function doCapture(kind: "page" | "selection"): Promise<void> {
  if (!conn || busy) return;
  const notebookId = notebookSelect.value;
  const nb = notebooks.find((n) => n.id === notebookId);
  const typedTitle = titleInput.value.trim();
  let body: CaptureBody;
  if (kind === "page") {
    if (!tab?.url || !isCapturableUrl(tab.url)) return;
    body = { notebook_id: notebookId, url: cleanPageUrl(tab.url) };
    if (typedTitle) body.title = truncate(typedTitle, 300);
  } else {
    body = selectionCaptureBody(notebookId, selection, isCapturableUrl(tab?.url) ? tab?.url : undefined, tab?.title);
    if (typedTitle) body.title = truncate(typedTitle, 300);
  }
  busy = true;
  updateButtons();
  setStatus(statusEl, "info", t("saving", "Saving…"));
  try {
    const res = await capture(conn, body);
    const link = webLink(conn.base, res.web_path);
    setStatus(
      statusEl,
      "ok",
      t("savedTo", `Saved to ${nb?.name ?? "the notebook"}. Processing continues on the server.`, nb?.name ?? ""),
      link ? { href: link, label: t("openInNotebook", "Open in Open Notebook") } : undefined,
    );
  } catch (err) {
    setStatus(statusEl, "error", (err as Error).message);
  } finally {
    busy = false;
    updateButtons();
  }
}

async function init(): Promise<void> {
  applyI18n();
  $("settings").addEventListener("click", openOptions);
  $("open-settings").addEventListener("click", openOptions);
  $("open-chat").addEventListener("click", () => {
    openChatPanel(windowId).then(
      () => window.close(),
      (err: Error) => setStatus(statusEl, "error", err.message),
    );
  });
  notebookSelect.addEventListener("change", () => {
    void rememberNotebook();
    updateButtons();
  });
  $("reload").addEventListener("click", () => void loadNotebooks());
  savePageBtn.addEventListener("click", () => void doCapture("page"));
  saveSelBtn.addEventListener("click", () => void doCapture("selection"));

  const [active] = await ext.tabs.query({ active: true, currentWindow: true });
  tab = active;
  windowId = active?.windowId;

  try {
    conn = await requireConnection();
  } catch (err) {
    $("setup").hidden = false;
    const p = $("setup").querySelector("p");
    if (p) p.textContent = (err as Error).message;
    return;
  }
  $("main").hidden = false;

  $("page-title").textContent = tab?.title || "";
  $("page-url").textContent = tab?.url || "";
  titleInput.placeholder = tab?.title ? truncate(tab.title, 80) : "";
  if (!isCapturableUrl(tab?.url)) {
    setStatus(statusEl, "info", t("pageNotCapturable", "This page cannot be saved (only http and https pages)."));
  }
  updateButtons();

  const [, sel] = await Promise.all([
    loadNotebooks(),
    tab?.id !== undefined && isCapturableUrl(tab.url) ? readSelection(tab.id) : Promise.resolve(""),
  ]);
  selection = sel;
  if (selection) {
    preview.textContent = truncate(selection.replace(/\s+/g, " "), 280);
    preview.hidden = false;
  }
  updateButtons();
}

void init();
