import { FuzzySuggestModal } from "obsidian";
import type { App, FuzzyMatch } from "obsidian";
import type { Notebook } from "./api";

/** Fuzzy picker for notebooks. The default notebook is listed (and so preselected) first. */
class NotebookSuggestModal extends FuzzySuggestModal<Notebook> {
  private chosen = false;

  constructor(
    app: App,
    private readonly notebooks: Notebook[],
    private readonly defaultId: string,
    placeholder: string,
    private readonly resolve: (notebook: Notebook | null) => void,
  ) {
    super(app);
    this.setPlaceholder(placeholder);
    this.setInstructions([
      { command: "↑↓", purpose: "to navigate" },
      { command: "↵", purpose: "to choose" },
      { command: "esc", purpose: "to cancel" },
    ]);
  }

  getItems(): Notebook[] {
    const def = this.notebooks.find((nb) => nb.id === this.defaultId);
    return def ? [def, ...this.notebooks.filter((nb) => nb !== def)] : this.notebooks;
  }

  getItemText(notebook: Notebook): string {
    return notebook.name;
  }

  renderSuggestion(match: FuzzyMatch<Notebook>, el: HTMLElement): void {
    super.renderSuggestion(match, el);
    const nb = match.item;
    if (nb.id === this.defaultId) el.createSpan({ cls: "open-notebook-badge", text: "default" });
    if (typeof nb.source_count === "number") {
      el.createDiv({
        cls: "open-notebook-suggest-meta",
        text: `${nb.source_count} sources · ${nb.note_count ?? 0} notes`,
      });
    }
  }

  onChooseItem(notebook: Notebook): void {
    this.chosen = true;
    this.resolve(notebook);
  }

  onClose(): void {
    super.onClose();
    // onClose runs before onChooseItem when an item is picked, so defer the "cancelled" check.
    window.setTimeout(() => {
      if (!this.chosen) this.resolve(null);
    }, 0);
  }
}

export function pickNotebook(
  app: App,
  notebooks: Notebook[],
  defaultId: string,
  placeholder = "Choose a notebook…",
): Promise<Notebook | null> {
  return new Promise((resolve) => {
    new NotebookSuggestModal(app, notebooks, defaultId, placeholder, resolve).open();
  });
}
