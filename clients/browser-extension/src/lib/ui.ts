/** Small DOM helpers shared by the popup, side panel and options page. */
import type { Notebook } from "./api";
import { ext, isFirefox } from "./ext";

export function $<T extends HTMLElement = HTMLElement>(id: string): T {
  const node = document.getElementById(id);
  if (!node) throw new Error(`Missing element #${id}`);
  return node as T;
}

export type StatusKind = "info" | "ok" | "error";

export function setStatus(node: HTMLElement, kind: StatusKind, message: string, link?: { href: string; label: string }): void {
  node.replaceChildren();
  node.className = `status status-${kind}`;
  node.hidden = !message;
  if (!message) return;
  node.append(document.createTextNode(message));
  if (link) {
    const a = document.createElement("a");
    a.href = link.href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = link.label;
    node.append(document.createTextNode(" "), a);
  }
}

/** Fill a <select> with notebooks; keeps `selected` when present. Option text uses textContent only. */
export function fillNotebookSelect(
  select: HTMLSelectElement,
  notebooks: Notebook[],
  selected: string,
  leading?: { value: string; label: string },
): void {
  select.replaceChildren();
  if (leading) select.append(new Option(leading.label, leading.value));
  for (const nb of notebooks) {
    const label = nb.name?.trim() || nb.id;
    select.append(new Option(label, nb.id));
  }
  const values = [...select.options].map((o) => o.value);
  if (selected && values.includes(selected)) select.value = selected;
  else if (values.length) select.value = values[0];
}

/**
 * Open the chat panel: Chrome side panel or Firefox sidebar. Must be called
 * synchronously from a click handler (both browsers require a user gesture), so
 * `windowId` is looked up in advance.
 */
export function openChatPanel(windowId: number | undefined): Promise<void> {
  if (isFirefox() && ext.sidebarAction) return ext.sidebarAction.open();
  if (ext.sidePanel && windowId !== undefined) return ext.sidePanel.open({ windowId });
  return Promise.reject(new Error("This browser has no side panel support."));
}
