import { MarkdownView, Notice, Plugin, TFile, TFolder } from "obsidian";
import type { WorkspaceLeaf } from "obsidian";
import { OpenNotebookClient, OpenNotebookError, errorMessage } from "./src/api";
import type { Notebook } from "./src/api";
import { ChatView, VIEW_TYPE_CHAT } from "./src/chat-view";
import { MAX_CAPTURE_CHARS, MAX_FOLDER_FILES, isInFolder, stripFrontmatter } from "./src/helpers";
import { pickNotebook } from "./src/notebook-modal";
import { pullNotebook } from "./src/pull";
import { DEFAULT_SETTINGS, OpenNotebookSettingTab } from "./src/settings";
import type { OpenNotebookSettings } from "./src/settings";

type SendOutcome = "sent" | "empty";

export default class OpenNotebookPlugin extends Plugin {
  settings: OpenNotebookSettings = { ...DEFAULT_SETTINGS };
  client!: OpenNotebookClient;
  private lastMarkdownView: MarkdownView | null = null;

  async onload(): Promise<void> {
    await this.loadSettings();
    this.client = new OpenNotebookClient(() => this.settings);

    this.registerView(VIEW_TYPE_CHAT, (leaf: WorkspaceLeaf) => new ChatView(leaf, this));
    this.addSettingTab(new OpenNotebookSettingTab(this.app, this));
    this.addRibbonIcon("message-square", "Ask Open Notebook", () => void this.activateChatView());

    this.addCommand({
      id: "send-current-note",
      name: "Send current note to notebook",
      checkCallback: (checking: boolean) => {
        const file = this.app.workspace.getActiveFile();
        if (!file || file.extension !== "md") return false;
        if (!checking) void this.sendNote(file);
        return true;
      },
    });

    this.addCommand({
      id: "send-current-folder",
      name: "Send folder of current note to notebook",
      checkCallback: (checking: boolean) => {
        const folder = this.app.workspace.getActiveFile()?.parent;
        if (!folder) return false;
        if (!checking) void this.sendFolder(folder);
        return true;
      },
    });

    this.addCommand({
      id: "ask",
      name: "Ask Open Notebook",
      callback: () => void this.activateChatView(),
    });

    this.addCommand({
      id: "pull-notebook",
      name: "Pull notebook into vault",
      callback: () => void this.pullNotebookCommand(),
    });

    this.registerEvent(
      this.app.workspace.on("file-menu", (menu, file) => {
        if (file instanceof TFolder) {
          menu.addItem((item) =>
            item
              .setTitle("Send folder to Open Notebook")
              .setIcon("upload")
              .onClick(() => void this.sendFolder(file)),
          );
        } else if (file instanceof TFile && file.extension === "md") {
          menu.addItem((item) =>
            item
              .setTitle("Send note to Open Notebook")
              .setIcon("upload")
              .onClick(() => void this.sendNote(file)),
          );
        }
      }),
    );

    // Remember the last focused editor so "Insert into current note" works from the sidebar.
    this.registerEvent(
      this.app.workspace.on("active-leaf-change", (leaf) => {
        if (leaf?.view instanceof MarkdownView) this.lastMarkdownView = leaf.view;
      }),
    );
  }

  onunload(): void {
    this.lastMarkdownView = null;
  }

  async loadSettings(): Promise<void> {
    const data = (await this.loadData()) as Partial<OpenNotebookSettings> | null;
    this.settings = { ...DEFAULT_SETTINGS, ...(data ?? {}) };
  }

  async saveSettings(): Promise<void> {
    await this.saveData(this.settings);
  }

  /** The editor to insert answers into: the active one, else the last focused one. */
  getTargetMarkdownView(): MarkdownView | null {
    const active = this.app.workspace.getActiveViewOfType(MarkdownView);
    if (active) return active;
    if (this.lastMarkdownView?.file && this.lastMarkdownView.leaf.view === this.lastMarkdownView) {
      return this.lastMarkdownView;
    }
    const leaf = this.app.workspace.getLeavesOfType("markdown")[0];
    return leaf && leaf.view instanceof MarkdownView ? leaf.view : null;
  }

  async activateChatView(): Promise<void> {
    const { workspace } = this.app;
    let leaf: WorkspaceLeaf | null = workspace.getLeavesOfType(VIEW_TYPE_CHAT)[0] ?? null;
    if (!leaf) {
      leaf = workspace.getRightLeaf(false);
      if (!leaf) {
        new Notice("Could not open the Open Notebook panel.");
        return;
      }
      await leaf.setViewState({ type: VIEW_TYPE_CHAT, active: true });
    }
    await workspace.revealLeaf(leaf);
    if (leaf.view instanceof ChatView) leaf.view.focusInput();
  }

  private async chooseNotebook(placeholder: string): Promise<Notebook | null> {
    let notebooks: Notebook[];
    try {
      notebooks = await this.client.listNotebooks();
    } catch (err) {
      new Notice(errorMessage(err), 10_000);
      return null;
    }
    if (!notebooks.length) {
      new Notice("No notebooks found. Create one in Open Notebook first.");
      return null;
    }
    return pickNotebook(this.app, notebooks, this.settings.defaultNotebookId, placeholder);
  }

  private async captureFile(file: TFile, notebook: Notebook): Promise<SendOutcome> {
    const raw = await this.app.vault.cachedRead(file);
    const text = stripFrontmatter(raw).trim();
    if (!text) return "empty";
    if (text.length > MAX_CAPTURE_CHARS) {
      throw new OpenNotebookError(`"${file.basename}" is longer than ${MAX_CAPTURE_CHARS.toLocaleString()} characters.`);
    }
    await this.client.capture({ notebook_id: notebook.id, text, title: file.basename });
    return "sent";
  }

  async sendNote(file: TFile): Promise<void> {
    const notebook = await this.chooseNotebook(`Send "${file.basename}" to…`);
    if (!notebook) return;
    const notice = new Notice(`Sending "${file.basename}" to ${notebook.name}…`, 0);
    try {
      const outcome = await this.captureFile(file, notebook);
      notice.hide();
      if (outcome === "empty") new Notice(`"${file.basename}" is empty; nothing was sent.`);
      else new Notice(`Sent "${file.basename}" to ${notebook.name}. Open Notebook is processing it.`);
    } catch (err) {
      notice.hide();
      new Notice(`Could not send "${file.basename}". ${errorMessage(err)}`, 10_000);
    }
  }

  async sendFolder(folder: TFolder): Promise<void> {
    const files = this.app.vault
      .getMarkdownFiles()
      .filter((f) => isInFolder(f.path, folder.path))
      .sort((a, b) => a.path.localeCompare(b.path));
    const label = folder.isRoot() ? "the vault" : `"${folder.name}"`;
    if (!files.length) {
      new Notice(`No Markdown notes in ${label}.`);
      return;
    }
    if (files.length > MAX_FOLDER_FILES) {
      new Notice(
        `${label} contains ${files.length} notes; the limit is ${MAX_FOLDER_FILES} per send. Choose a smaller folder.`,
        10_000,
      );
      return;
    }
    const notebook = await this.chooseNotebook(`Send ${files.length} notes from ${label} to…`);
    if (!notebook) return;

    const notice = new Notice(`Sending ${files.length} notes to ${notebook.name}…`, 0);
    let sent = 0;
    let empty = 0;
    const failures: string[] = [];
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      notice.setMessage(`Sending ${i + 1}/${files.length} to ${notebook.name}: ${file.basename}`);
      try {
        if ((await this.captureFile(file, notebook)) === "sent") sent += 1;
        else empty += 1;
      } catch (err) {
        failures.push(`${file.basename}: ${errorMessage(err)}`);
        // No point continuing with a bad key or an unreachable server.
        if (err instanceof OpenNotebookError && (err.status === 401 || err.status === 0)) {
          failures.push(`Stopped after ${i + 1} of ${files.length} notes.`);
          break;
        }
      }
    }
    notice.hide();
    const parts = [`Sent ${sent} of ${files.length} notes to ${notebook.name}.`];
    if (empty) parts.push(`${empty} empty skipped.`);
    if (failures.length) {
      parts.push(`${failures.length} problem(s): ${failures.slice(0, 3).join(" | ")}`);
      console.warn("Open Notebook: folder send problems", failures);
    }
    new Notice(parts.join(" "), failures.length ? 15_000 : 6_000);
  }

  private async pullNotebookCommand(): Promise<void> {
    const notebook = await this.chooseNotebook("Pull which notebook into the vault?");
    if (!notebook) return;
    const notice = new Notice(`Pulling "${notebook.name}"…`, 0);
    try {
      const r = await pullNotebook(this.app, this.client, notebook, this.settings.pullFolder, (msg) =>
        notice.setMessage(msg),
      );
      notice.hide();
      const summary =
        `Pulled "${notebook.name}" into ${r.folder}: ${r.notes} notes, ${r.artifacts} Studio outputs ` +
        `(${r.created} new, ${r.updated} updated, ${r.unchanged} unchanged` +
        (r.failed ? `, ${r.failed} failed` : "") +
        ").";
      new Notice(r.failed ? `${summary} ${r.errors.slice(0, 2).join(" | ")}` : summary, r.failed ? 15_000 : 8_000);
      if (r.errors.length) console.warn("Open Notebook: pull problems", r.errors);
    } catch (err) {
      notice.hide();
      new Notice(`Pull failed. ${errorMessage(err)}`, 10_000);
    }
  }
}
