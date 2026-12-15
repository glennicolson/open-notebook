// Tiny DOM helpers. Text always goes through textContent / text nodes, never innerHTML.

type Child = Node | string | null | undefined | false;

export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  props: { class?: string; title?: string; attrs?: Record<string, string> } = {},
  ...children: Child[]
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (props.class) el.className = props.class;
  if (props.title) el.title = props.title;
  for (const [k, v] of Object.entries(props.attrs ?? {})) el.setAttribute(k, v);
  for (const c of children) {
    if (c === null || c === undefined || c === false) continue;
    el.append(typeof c === 'string' ? document.createTextNode(c) : c);
  }
  return el;
}

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`Missing element #${id}`);
  return el as T;
}

export function clear(el: Element): void {
  el.replaceChildren();
}

export function setStatus(el: HTMLElement, text: string, tone: 'info' | 'error' | 'ok' | 'warn' = 'info'): void {
  el.textContent = text;
  el.dataset.tone = tone;
  el.hidden = !text;
}

export const isMac = /Mac/i.test(navigator.platform || navigator.userAgent);
