import { TFile, TFolder, normalizePath } from "obsidian";
import type { App } from "obsidian";
import type { Notebook, OpenNotebookClient } from "./api";
import { errorMessage } from "./api";
import { buildPulledFile, notebookWebUrl, parseFrontmatter, sanitizeFileName, uniqueFileName } from "./helpers";

export interface PullResult {
  folder: string;
  notes: number;
  artifacts: number;
  created: number;
  updated: number;
  unchanged: number;
  failed: number;
  errors: string[];
}

type WriteOutcome = "created" | "updated" | "unchanged";

async function ensureFolder(app: App, path: string): Promise<void> {
  const parts = normalizePath(path).split("/").filter(Boolean);
  let current = "";
  for (const part of parts) {
    current = current ? `${current}/${part}` : part;
    const existing = app.vault.getAbstractFileByPath(current);
    if (existing instanceof TFolder) continue;
    if (existing) throw new Error(`"${current}" exists and is not a folder.`);
    await app.vault.createFolder(current);
  }
}

/**
 * Writes pulled items into one folder. An existing file is only overwritten when its
 * frontmatter carries the same `open_notebook_id`; any other file keeps its content and
 * the new file gets a " (2)" style suffix instead.
 */
class SafeFolderWriter {
  private byId = new Map<string, TFile>();
  private takenLower = new Set<string>();

  private constructor(
    private readonly app: App,
    private readonly folder: string,
  ) {}

  static async open(app: App, folder: string): Promise<SafeFolderWriter> {
    await ensureFolder(app, folder);
    const writer = new SafeFolderWriter(app, folder);
    const dir = app.vault.getAbstractFileByPath(folder);
    if (dir instanceof TFolder) {
      for (const child of dir.children) {
        writer.takenLower.add(child.name.toLowerCase());
        if (child instanceof TFile && child.extension === "md") {
          const id = parseFrontmatter(await app.vault.cachedRead(child)).open_notebook_id;
          if (id && !writer.byId.has(id)) writer.byId.set(id, child);
        }
      }
    }
    return writer;
  }

  async write(id: string, title: string, content: string): Promise<WriteOutcome> {
    const existing = this.byId.get(id);
    if (existing) {
      const old = await this.app.vault.read(existing);
      if (old === content) return "unchanged";
      await this.app.vault.modify(existing, content);
      return "updated";
    }
    const name = uniqueFileName(sanitizeFileName(title), (candidate) => this.takenLower.has(candidate.toLowerCase()));
    const path = normalizePath(`${this.folder}/${name}`);
    this.takenLower.add(name.toLowerCase());
    const file = await this.app.vault.create(path, content);
    this.byId.set(id, file);
    return "created";
  }
}

function isMarkdownExportable(a: { status: string; output_format?: string; export_formats?: string[] }): boolean {
  if (a.status !== "completed") return false;
  if (Array.isArray(a.export_formats) && a.export_formats.length) return a.export_formats.includes("markdown");
  return !a.output_format || a.output_format === "markdown";
}

export async function pullNotebook(
  app: App,
  client: OpenNotebookClient,
  notebook: Notebook,
  pullFolder: string,
  onProgress: (message: string) => void = () => undefined,
): Promise<PullResult> {
  const server = client.serverUrl;
  const base = normalizePath(`${pullFolder || "Open Notebook"}/${sanitizeFileName(notebook.name)}`);
  const result: PullResult = {
    folder: base,
    notes: 0,
    artifacts: 0,
    created: 0,
    updated: 0,
    unchanged: 0,
    failed: 0,
    errors: [],
  };
  const tally = (outcome: WriteOutcome) => {
    result[outcome] += 1;
  };
  const sourceUrl = notebookWebUrl(server, notebook.id);

  onProgress(`Fetching notes and Studio outputs of "${notebook.name}"…`);
  const [notes, artifacts] = await Promise.all([client.listNotes(notebook.id), client.listArtifacts(notebook.id)]);
  const exportable = artifacts.filter(isMarkdownExportable);

  if (notes.length) {
    const writer = await SafeFolderWriter.open(app, `${base}/Notes`);
    for (const note of notes) {
      const title = (note.title && note.title.trim()) || "Untitled note";
      try {
        const content = buildPulledFile(
          {
            open_notebook_id: note.id,
            notebook: notebook.name,
            title,
            type: note.note_type === "ai" ? "ai-note" : "note",
            updated: note.updated ?? null,
            source_url: sourceUrl,
          },
          note.content ?? "",
        );
        tally(await writer.write(note.id, title, content));
        result.notes += 1;
      } catch (err) {
        result.failed += 1;
        result.errors.push(`${title}: ${errorMessage(err)}`);
      }
    }
  }

  if (exportable.length) {
    const writer = await SafeFolderWriter.open(app, `${base}/Studio`);
    let i = 0;
    for (const artifact of exportable) {
      i += 1;
      const title = (artifact.title && artifact.title.trim()) || artifact.type_title || "Studio output";
      onProgress(`Exporting Studio output ${i}/${exportable.length}: ${title}`);
      try {
        const markdown = await client.exportArtifactMarkdown(artifact.id);
        const content = buildPulledFile(
          {
            open_notebook_id: artifact.id,
            notebook: notebook.name,
            title,
            type: artifact.type_title ? `studio: ${artifact.type_title}` : "studio",
            updated: artifact.updated ?? null,
            source_url: sourceUrl,
          },
          markdown ?? "",
        );
        tally(await writer.write(artifact.id, title, content));
        result.artifacts += 1;
      } catch (err) {
        result.failed += 1;
        result.errors.push(`${title}: ${errorMessage(err)}`);
      }
    }
  }

  return result;
}
