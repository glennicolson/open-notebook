import { describe, expect, it } from "vitest";
import { buildManifest, GECKO_ID } from "../src/manifest";
import messages from "../static/_locales/en/messages.json";

const chromeM = buildManifest("chrome", "1.2.3") as Record<string, any>;
const firefoxM = buildManifest("firefox", "1.2.3") as Record<string, any>;

describe("manifest generation", () => {
  it("is Manifest V3 with the given version for both targets", () => {
    for (const m of [chromeM, firefoxM]) {
      expect(m.manifest_version).toBe(3);
      expect(m.version).toBe("1.2.3");
      expect(m.default_locale).toBe("en");
      expect(m.action.default_popup).toBe("popup.html");
      expect(m.options_ui.page).toBe("options.html");
    }
  });

  it("declares no broad host permissions, only optional ones", () => {
    for (const m of [chromeM, firefoxM]) {
      expect(m.host_permissions).toBeUndefined();
      expect(m.content_scripts).toBeUndefined();
      expect(m.optional_host_permissions).toEqual(["http://*/*", "https://*/*"]);
      expect(m.permissions).not.toContain("<all_urls>");
      expect(m.permissions).not.toContain("tabs");
    }
  });

  it("uses a service worker and side_panel for Chrome", () => {
    expect(chromeM.background).toEqual({ service_worker: "background.js" });
    expect(chromeM.side_panel).toEqual({ default_path: "sidepanel.html" });
    expect(chromeM.permissions).toContain("sidePanel");
    expect(chromeM.sidebar_action).toBeUndefined();
    expect(chromeM.browser_specific_settings).toBeUndefined();
  });

  it("uses background scripts, sidebar_action and a gecko id for Firefox", () => {
    expect(firefoxM.background).toEqual({ scripts: ["background.js"] });
    expect(firefoxM.sidebar_action.default_panel).toBe("sidepanel.html");
    expect(firefoxM.side_panel).toBeUndefined();
    expect(firefoxM.permissions).not.toContain("sidePanel");
    expect(firefoxM.browser_specific_settings.gecko.id).toBe(GECKO_ID);
    expect(firefoxM.browser_specific_settings.gecko.strict_min_version).toBe("128.0");
  });

  it("keeps permissions minimal", () => {
    expect([...chromeM.permissions].sort()).toEqual(
      ["activeTab", "contextMenus", "notifications", "scripting", "sidePanel", "storage"].sort(),
    );
  });

  it("only uses __MSG_ keys that exist in _locales/en/messages.json", () => {
    for (const m of [chromeM, firefoxM]) {
      const keys = [...JSON.stringify(m).matchAll(/__MSG_(\w+)__/g)].map((x) => x[1]);
      expect(keys.length).toBeGreaterThan(0);
      for (const k of keys) expect((messages as Record<string, unknown>)[k], k).toBeDefined();
    }
  });

  it("does not share state between calls", () => {
    const a = buildManifest("chrome", "1.0.0") as Record<string, any>;
    const b = buildManifest("firefox", "1.0.0") as Record<string, any>;
    expect(b.permissions).not.toContain("sidePanel");
    expect(a.permissions).toContain("sidePanel");
  });
});
