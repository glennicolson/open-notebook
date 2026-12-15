/**
 * One handle for the WebExtension API in Chrome/Edge and Firefox.
 *
 * Firefox exposes the promise-based `browser.*` namespace; Chrome (MV3) exposes
 * promise-returning `chrome.*`. The subset used here has the same shape in both.
 */

interface FirefoxSidebarAction {
  open(): Promise<void>;
  close(): Promise<void>;
  toggle?(): Promise<void>;
}

type Ext = typeof chrome & { sidebarAction?: FirefoxSidebarAction };

const g = globalThis as unknown as { browser?: Ext; chrome?: Ext };

export const ext: Ext = (g.browser ?? g.chrome) as Ext;

/** True in Firefox (sidebar_action), false in Chrome/Edge (side_panel). */
export function isFirefox(): boolean {
  return typeof g.browser !== "undefined" && typeof ext.sidebarAction !== "undefined";
}

/** Localised string from _locales/<lang>/messages.json, with a fallback. */
export function t(key: string, fallback: string, substitutions?: string | string[]): string {
  try {
    const msg = ext.i18n?.getMessage(key, substitutions);
    if (msg) return msg;
  } catch {
    // i18n is unavailable outside the extension (e.g. tests).
  }
  if (substitutions === undefined) return fallback;
  const subs = Array.isArray(substitutions) ? substitutions : [substitutions];
  return fallback.replace(/\$(\d)/g, (_m, d: string) => subs[Number(d) - 1] ?? "");
}

/** Fill every element carrying data-i18n="key" (textContent) / data-i18n-placeholder / data-i18n-title. */
export function applyI18n(root: ParentNode = document): void {
  root.querySelectorAll<HTMLElement>("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (key) el.textContent = t(key, el.textContent ?? "");
  });
  root.querySelectorAll<HTMLElement>("[data-i18n-placeholder]").forEach((el) => {
    const key = el.dataset.i18nPlaceholder;
    if (key && "placeholder" in el) {
      (el as HTMLInputElement).placeholder = t(key, (el as HTMLInputElement).placeholder);
    }
  });
  root.querySelectorAll<HTMLElement>("[data-i18n-title]").forEach((el) => {
    const key = el.dataset.i18nTitle;
    if (key) el.title = t(key, el.title);
  });
}
