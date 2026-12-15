import { Component, ItemView, MarkdownRenderer, Notice, setIcon } from "obsidian";
import type { WorkspaceLeaf } from "obsidian";
import type OpenNotebookPlugin from "../main";
import { errorMessage } from "./api";
import { MAX_QUESTION_CHARS, formatSourcesMarkdown, linkCitations } from "./helpers";
import type { NumberedSource } from "./helpers";

export const VIEW_TYPE_CHAT = "open-notebook-chat";

/** Right-sidebar view: ask the library or one notebook, render the answer with numbered citations. */
export class ChatView extends ItemView {
  private readonly plugin: OpenNotebookPlugin;
  private scopeSelect!: HTMLSelectElement;
  private input!: HTMLTextAreaElement;
  private askButton!: HTMLButtonElement;
  private statusEl!: HTMLElement;
  private answerEl!: HTMLElement;
  private sourcesEl!: HTMLElement;
  private actionsEl!: HTMLElement;
  private renderComponent: Component | null = null;
  private timer: number | null = null;
  private busy = false;
  private lastMarkdown = "";

  constructor(leaf: WorkspaceLeaf, plugin: OpenNotebookPlugin) {
    super(leaf);
    this.plugin = plugin;
  }

  getViewType(): string {
    return VIEW_TYPE_CHAT;
  }

  getDisplayText(): string {
    return "Open Notebook";
  }

  getIcon(): string {
    return "message-square";
  }

  async onOpen(): Promise<void> {
    const root = this.contentEl;
    root.empty();
    root.addClass("open-notebook-chat");

    const scopeRow = root.createDiv({ cls: "open-notebook-scope-row" });
    scopeRow.createEl("label", { text: "Scope", attr: { for: "open-notebook-scope" } });
    this.scopeSelect = scopeRow.createEl("select", { cls: "dropdown", attr: { id: "open-notebook-scope" } });
    this.scopeSelect.createEl("option", { text: "Whole library", attr: { value: "" } });
    this.scopeSelect.addEventListener("change", () => {
      this.plugin.settings.chatScope = this.scopeSelect.value;
      void this.plugin.saveSettings();
    });
    const refresh = scopeRow.createEl("button", {
      cls: "clickable-icon",
      attr: { "aria-label": "Reload notebooks" },
    });
    setIcon(refresh, "refresh-cw");
    refresh.addEventListener("click", () => void this.loadScopes(true));

    this.input = root.createEl("textarea", {
      cls: "open-notebook-question",
      attr: { placeholder: "Ask your library… (Ctrl/Cmd+Enter to send)", rows: "4", maxlength: String(MAX_QUESTION_CHARS) },
    });
    this.input.addEventListener("keydown", (evt) => {
      if (evt.key === "Enter" && (evt.metaKey || evt.ctrlKey)) {
        evt.preventDefault();
        void this.ask();
      }
    });

    const buttonRow = root.createDiv({ cls: "open-notebook-button-row" });
    this.askButton = buttonRow.createEl("button", { text: "Ask", cls: "mod-cta" });
    this.askButton.addEventListener("click", () => void this.ask());

    this.statusEl = root.createDiv({ cls: "open-notebook-status" });
    this.answerEl = root.createDiv({ cls: "open-notebook-answer markdown-rendered" });
    this.sourcesEl = root.createDiv({ cls: "open-notebook-sources" });
    this.actionsEl = root.createDiv({ cls: "open-notebook-actions" });

    // Open every http(s) link of the answer in the system browser.
    this.answerEl.addEventListener("click", (evt) => {
      const target = evt.target instanceof HTMLElement ? evt.target.closest("a") : null;
      const href = target?.getAttribute("href") ?? "";
      if (/^https?:\/\//i.test(href)) {
        evt.preventDefault();
        window.open(href, "_blank");
      }
    });

    const copyButton = this.actionsEl.createEl("button", { text: "Copy answer as Markdown (with citations)" });
    copyButton.addEventListener("click", () => void this.copyAnswer());
    const insertButton = this.actionsEl.createEl("button", { text: "Insert into current note" });
    insertButton.addEventListener("click", () => this.insertAnswer());
    this.actionsEl.hide();

    await this.loadScopes(false);
  }

  async onClose(): Promise<void> {
    this.stopTimer();
    this.renderComponent?.unload();
    this.renderComponent = null;
  }

  focusInput(): void {
    this.input?.focus();
  }

  private async loadScopes(showErrors: boolean): Promise<void> {
    const wanted = this.scopeSelect.value || this.plugin.settings.chatScope;
    try {
      const notebooks = await this.plugin.client.listNotebooks();
      this.scopeSelect.empty();
      this.scopeSelect.createEl("option", { text: "Whole library", attr: { value: "" } });
      for (const nb of notebooks) this.scopeSelect.createEl("option", { text: nb.name, attr: { value: nb.id } });
      this.scopeSelect.value = notebooks.some((nb) => nb.id === wanted) ? wanted : "";
    } catch (err) {
      if (showErrors) new Notice(errorMessage(err), 10_000);
      else this.statusEl?.setText(`Could not load notebooks: ${errorMessage(err)}`);
    }
  }

  private stopTimer(): void {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
  }

  private async ask(): Promise<void> {
    const question = this.input.value.trim();
    if (!question || this.busy) return;
    if (question.length > MAX_QUESTION_CHARS) {
      new Notice(`Questions are limited to ${MAX_QUESTION_CHARS} characters.`);
      return;
    }
    const scope = this.scopeSelect.value;
    this.busy = true;
    this.askButton.disabled = true;
    this.statusEl.removeClass("open-notebook-error");
    const started = Date.now();
    const tick = () => this.statusEl.setText(`Thinking… ${Math.round((Date.now() - started) / 1000)} s`);
    tick();
    this.timer = window.setInterval(tick, 1000);

    try {
      const res = await this.plugin.client.ask(question, scope ? [scope] : []);
      const server = this.plugin.client.serverUrl;
      const { markdown, sources } = linkCitations(res.answer ?? "", res.citations ?? [], server);
      await this.renderAnswer(markdown, sources);
      const sourcesMd = formatSourcesMarkdown(sources);
      this.lastMarkdown = sourcesMd ? `${markdown.trim()}\n\n${sourcesMd}` : `${markdown.trim()}\n`;
      this.actionsEl.show();
      const secs = Math.round((Date.now() - started) / 1000);
      this.statusEl.setText(`Answered in ${secs} s${typeof res.context_items === "number" ? ` · ${res.context_items} context items` : ""}`);
    } catch (err) {
      this.statusEl.setText(errorMessage(err));
      this.statusEl.addClass("open-notebook-error");
    } finally {
      this.stopTimer();
      this.busy = false;
      this.askButton.disabled = false;
    }
  }

  private async renderAnswer(markdown: string, sources: NumberedSource[]): Promise<void> {
    this.renderComponent?.unload();
    this.renderComponent = new Component();
    this.addChild(this.renderComponent);
    this.answerEl.empty();
    await MarkdownRenderer.render(this.app, markdown, this.answerEl, "", this.renderComponent);

    this.sourcesEl.empty();
    if (!sources.length) return;
    this.sourcesEl.createEl("h4", { text: "Sources" });
    const list = this.sourcesEl.createEl("ol");
    for (const src of sources) {
      const item = list.createEl("li", { attr: { value: String(src.n) } });
      if (src.url) {
        const url = src.url;
        const link = item.createEl("a", { text: src.title, cls: "external-link", attr: { href: url, title: url } });
        link.addEventListener("click", (evt) => {
          evt.preventDefault();
          window.open(url, "_blank");
        });
      } else {
        item.createSpan({ text: src.title });
      }
      if (src.notebooks.length) {
        item.createSpan({ cls: "open-notebook-source-notebooks", text: ` (${src.notebooks.join(", ")})` });
      }
    }
  }

  private async copyAnswer(): Promise<void> {
    if (!this.lastMarkdown) return;
    try {
      await navigator.clipboard.writeText(this.lastMarkdown);
      new Notice("Answer copied as Markdown.");
    } catch (err) {
      new Notice(`Could not copy: ${errorMessage(err)}`);
    }
  }

  private insertAnswer(): void {
    if (!this.lastMarkdown) return;
    const view = this.plugin.getTargetMarkdownView();
    if (!view) {
      new Notice("Open a note in the editor first.");
      return;
    }
    view.editor.replaceSelection(this.lastMarkdown);
    new Notice(`Inserted answer into ${view.file?.basename ?? "the note"}.`);
  }
}
