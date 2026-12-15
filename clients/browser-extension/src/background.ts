/**
 * Background (Chrome service worker / Firefox event page).
 *
 * Owns the "Add to Open Notebook" context menu. All listeners are registered at
 * the top level so the worker can be woken up by them. Network calls happen here,
 * never in a content script; the only injected code reads the current selection.
 */
import { ApiError, capture, selectionCaptureBody, truncate, type CaptureBody } from "./lib/api";
import { ext, t } from "./lib/ext";
import { getSettings, requireConnection } from "./lib/settings";
import { cleanPageUrl, isCapturableUrl, webLink } from "./lib/url";

const MENU_ID = "open-notebook-add";
const NOTIFY_PREFIX = "on-open:";
const ICON = "icons/icon-128.png";

function createMenus(): void {
  void ext.contextMenus.removeAll().then(() => {
    ext.contextMenus.create({
      id: MENU_ID,
      title: t("menuAdd", "Add to Open Notebook"),
      contexts: ["page", "selection", "link"],
    });
  });
}

ext.runtime.onInstalled.addListener((details) => {
  createMenus();
  if (details.reason === "install") {
    void getSettings().then((s) => {
      if (!s.serverUrl) void ext.runtime.openOptionsPage();
    });
  }
});

// Also (re)create the menu on browser start; removeAll() first keeps this idempotent.
ext.runtime.onStartup.addListener(createMenus);

ext.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId !== MENU_ID) return;
  void handleMenuClick(info, tab);
});

ext.notifications?.onClicked.addListener((id) => {
  if (!id.startsWith(NOTIFY_PREFIX)) return;
  const url = id.slice(NOTIFY_PREFIX.length).replace(/#\d+$/, "");
  void ext.tabs.create({ url });
  void ext.notifications.clear(id);
});

async function readSelection(tabId: number | undefined, frameId: number | undefined): Promise<string> {
  if (tabId === undefined) return "";
  try {
    const results = await ext.scripting.executeScript({
      target: frameId ? { tabId, frameIds: [frameId] } : { tabId },
      func: () => String(globalThis.getSelection?.() ?? ""),
    });
    const value = results?.[0]?.result;
    return typeof value === "string" ? value : "";
  } catch {
    // Pages like the web store or PDF viewers do not allow script injection.
    return "";
  }
}

async function handleMenuClick(info: chrome.contextMenus.OnClickData, tab: chrome.tabs.Tab | undefined): Promise<void> {
  try {
    const conn = await requireConnection();
    const settings = await getSettings();
    if (!settings.lastNotebookId) {
      throw new ApiError(
        "config",
        "Choose a notebook first: click the Open Notebook toolbar button and pick one. It will be remembered.",
      );
    }
    const notebookId = settings.lastNotebookId;
    const pageUrl = tab?.url ?? info.pageUrl;
    let body: CaptureBody;

    if (info.selectionText) {
      // The menu's selectionText collapses whitespace; read the real selection when possible.
      const full = (await readSelection(tab?.id, info.frameId)).trim();
      const text = full.length >= info.selectionText.trim().length ? full : info.selectionText;
      body = selectionCaptureBody(notebookId, text, isCapturableUrl(pageUrl) ? pageUrl : undefined, tab?.title);
    } else if (info.linkUrl) {
      if (!isCapturableUrl(info.linkUrl)) throw new ApiError("validation", "Only http and https links can be added.");
      body = { notebook_id: notebookId, url: cleanPageUrl(info.linkUrl) };
    } else {
      if (!isCapturableUrl(pageUrl)) throw new ApiError("validation", "Only http and https pages can be added.");
      body = { notebook_id: notebookId, url: cleanPageUrl(pageUrl!) };
      if (tab?.title) body.title = truncate(tab.title, 200);
    }

    const res = await capture(conn, body);
    const link = webLink(conn.base, res.web_path);
    const what = "text" in body ? "Selection" : info.linkUrl ? "Link" : "Page";
    await notify(
      true,
      `${what} added to ${settings.lastNotebookName || "your notebook"}`,
      "Processing continues on the server." + (link ? " Click to open it." : ""),
      link,
    );
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    await notify(false, "Could not add to Open Notebook", message, null);
  }
}

let badgeTimer: ReturnType<typeof setTimeout> | undefined;

async function notify(ok: boolean, title: string, message: string, link: string | null): Promise<void> {
  try {
    await ext.action.setBadgeBackgroundColor({ color: ok ? "#15803d" : "#b91c1c" });
    await ext.action.setBadgeText({ text: ok ? "✓" : "!" });
    if (badgeTimer) clearTimeout(badgeTimer);
    badgeTimer = setTimeout(() => void ext.action.setBadgeText({ text: "" }), 6000);
  } catch {
    // badge is best effort
  }
  try {
    const id = link ? `${NOTIFY_PREFIX}${link}#${Date.now()}` : `on-${Date.now()}`;
    await ext.notifications.create(id, {
      type: "basic",
      iconUrl: ext.runtime.getURL(ICON),
      title,
      message,
    });
  } catch {
    // notifications may be disabled at the OS level; the badge still shows the result
  }
}
