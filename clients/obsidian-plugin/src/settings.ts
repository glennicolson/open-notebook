import { Notice, PluginSettingTab, Setting } from "obsidian";
import type { App, DropdownComponent } from "obsidian";
import type OpenNotebookPlugin from "../main";
import { errorMessage } from "./api";
import { normalizeServerUrl } from "./helpers";

export interface OpenNotebookSettings {
  serverUrl: string;
  /** Stored only in this plugin's data.json; never shown again after saving. */
  accessKey: string;
  defaultNotebookId: string;
  defaultNotebookName: string;
  pullFolder: string;
  /** Last scope used in the chat view ("" = whole library). */
  chatScope: string;
}

export const DEFAULT_SETTINGS: OpenNotebookSettings = {
  serverUrl: "",
  accessKey: "",
  defaultNotebookId: "",
  defaultNotebookName: "",
  pullFolder: "Open Notebook",
  chatScope: "",
};

export class OpenNotebookSettingTab extends PluginSettingTab {
  private readonly plugin: OpenNotebookPlugin;
  private notebookDropdown: DropdownComponent | null = null;
  private notebookSetting: Setting | null = null;

  constructor(app: App, plugin: OpenNotebookPlugin) {
    super(app, plugin);
    this.plugin = plugin;
  }

  display(): void {
    const { containerEl } = this;
    const settings = this.plugin.settings;
    containerEl.empty();

    new Setting(containerEl)
      .setName("Server URL")
      .setDesc("Address of your Open Notebook web app, e.g. https://notebook.example.com or http://localhost:8502.")
      .addText((text) =>
        text
          .setPlaceholder("https://notebook.example.com")
          .setValue(settings.serverUrl)
          .onChange(async (value) => {
            settings.serverUrl = value.trim();
            await this.plugin.saveSettings();
          }),
      );

    new Setting(containerEl)
      .setName("Access key")
      .setDesc(
        "Create one in Open Notebook under Settings > Access keys. It is stored in this plugin's data file and is never shown again; type a new key to replace it.",
      )
      .addText((text) => {
        text.inputEl.type = "password";
        text.inputEl.autocomplete = "off";
        text.inputEl.spellcheck = false;
        text.setPlaceholder(settings.accessKey ? "Saved (hidden). Type to replace" : "onk_...");
        text.onChange(async (value) => {
          const key = value.trim();
          if (!key) return;
          settings.accessKey = key;
          await this.plugin.saveSettings();
        });
      })
      .addExtraButton((button) =>
        button
          .setIcon("trash")
          .setTooltip("Forget the saved access key")
          .onClick(async () => {
            settings.accessKey = "";
            await this.plugin.saveSettings();
            new Notice("Open Notebook access key removed.");
            this.display();
          }),
      );

    new Setting(containerEl)
      .setName("Test connection")
      .setDesc("Checks the server URL and access key.")
      .addButton((button) =>
        button.setButtonText("Test connection").onClick(async () => {
          button.setDisabled(true);
          try {
            const res = await this.plugin.client.ping();
            new Notice(
              `Connected to Open Notebook at ${normalizeServerUrl(settings.serverUrl)}` +
                (res?.api_version ? ` (API v${res.api_version}).` : "."),
            );
            void this.loadNotebooks();
          } catch (err) {
            new Notice(`Connection failed. ${errorMessage(err)}`, 10_000);
          } finally {
            button.setDisabled(false);
          }
        }),
      );

    this.notebookSetting = new Setting(containerEl)
      .setName("Default notebook")
      .setDesc("Preselected when you send notes or folders.")
      .addDropdown((dropdown) => {
        this.notebookDropdown = dropdown;
        dropdown.addOption("", "(none)");
        if (settings.defaultNotebookId) {
          dropdown.addOption(settings.defaultNotebookId, settings.defaultNotebookName || settings.defaultNotebookId);
        }
        dropdown.setValue(settings.defaultNotebookId);
        dropdown.onChange(async (value) => {
          settings.defaultNotebookId = value;
          const option = Array.from(dropdown.selectEl.options).find((o) => o.value === value);
          settings.defaultNotebookName = value && option ? option.text : "";
          await this.plugin.saveSettings();
        });
      })
      .addExtraButton((button) =>
        button
          .setIcon("refresh-cw")
          .setTooltip("Reload notebooks from the server")
          .onClick(() => void this.loadNotebooks(true)),
      );

    new Setting(containerEl)
      .setName("Folder for pulled notebooks")
      .setDesc('"Pull notebook into vault" writes to <folder>/<notebook>/Notes and /Studio.')
      .addText((text) =>
        text
          .setPlaceholder(DEFAULT_SETTINGS.pullFolder)
          .setValue(settings.pullFolder)
          .onChange(async (value) => {
            settings.pullFolder = value.trim().replace(/^\/+|\/+$/g, "") || DEFAULT_SETTINGS.pullFolder;
            await this.plugin.saveSettings();
          }),
      );

    if (settings.serverUrl) void this.loadNotebooks();
  }

  private async loadNotebooks(showErrors = false): Promise<void> {
    const dropdown = this.notebookDropdown;
    if (!dropdown) return;
    const settings = this.plugin.settings;
    try {
      const notebooks = await this.plugin.client.listNotebooks();
      dropdown.selectEl.empty();
      dropdown.addOption("", "(none)");
      for (const nb of notebooks) dropdown.addOption(nb.id, nb.name);
      if (settings.defaultNotebookId && !notebooks.some((nb) => nb.id === settings.defaultNotebookId)) {
        dropdown.addOption(settings.defaultNotebookId, `${settings.defaultNotebookName || settings.defaultNotebookId} (not found)`);
      }
      dropdown.setValue(settings.defaultNotebookId);
      this.notebookSetting?.setDesc(`Preselected when you send notes or folders. ${notebooks.length} notebooks loaded.`);
    } catch (err) {
      this.notebookSetting?.setDesc(`Could not load notebooks: ${errorMessage(err)}`);
      if (showErrors) new Notice(errorMessage(err), 10_000);
    }
  }
}
