/**
 * Manifest generation for both targets. Pure; used by scripts/build.mjs and tested
 * in test/manifest.test.ts.
 *
 * Chrome/Edge: background service worker + side_panel + "sidePanel" permission.
 * Firefox (128+): background scripts (event page) + sidebar_action + gecko id.
 * Both: no host_permissions at all; the configured server's origin is requested at
 * runtime from optional_host_permissions.
 */

export type Target = "chrome" | "firefox";

export const GECKO_ID = "open-notebook@example.org";
export const FIREFOX_MIN_VERSION = "128.0";
export const CHROME_MIN_VERSION = "116";

export const ICON_SIZES = [16, 32, 48, 128] as const;

export function iconMap(): Record<string, string> {
  return Object.fromEntries(ICON_SIZES.map((s) => [String(s), `icons/icon-${s}.png`]));
}

export const BASE_PERMISSIONS = ["storage", "contextMenus", "activeTab", "scripting", "notifications"] as const;

export function buildManifest(target: Target, version: string): Record<string, unknown> {
  const icons = iconMap();
  const manifest: Record<string, unknown> = {
    manifest_version: 3,
    name: "__MSG_extName__",
    short_name: "Open Notebook",
    description: "__MSG_extDescription__",
    version,
    default_locale: "en",
    icons,
    action: {
      default_title: "__MSG_actionTitle__",
      default_popup: "popup.html",
      default_icon: icons,
    },
    options_ui: {
      page: "options.html",
      open_in_tab: true,
    },
    permissions: [...BASE_PERMISSIONS] as string[],
    optional_host_permissions: ["http://*/*", "https://*/*"],
  };

  if (target === "chrome") {
    manifest.minimum_chrome_version = CHROME_MIN_VERSION;
    manifest.background = { service_worker: "background.js" };
    manifest.side_panel = { default_path: "sidepanel.html" };
    (manifest.permissions as string[]).push("sidePanel");
  } else {
    manifest.background = { scripts: ["background.js"] };
    manifest.sidebar_action = {
      default_title: "__MSG_sidebarTitle__",
      default_panel: "sidepanel.html",
      default_icon: icons,
      open_at_install: false,
    };
    manifest.browser_specific_settings = {
      gecko: {
        id: GECKO_ID,
        strict_min_version: FIREFOX_MIN_VERSION,
        // Data only goes to the server the user configures, never to the developer.
        data_collection_permissions: { required: ["none"] },
      },
    };
  }
  return manifest;
}
