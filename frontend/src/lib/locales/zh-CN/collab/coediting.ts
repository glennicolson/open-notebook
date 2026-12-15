import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "你",
  connecting: "正在加入实时会话…",
  reconnecting: "连接已断开，正在重新连接。你的更改会保留。",
  onlyYou: "只有你在编辑",
  editingWith: "同时在编辑：{{count}} 人",
  editorLabel: "笔记正文（实时编辑）",
  viewingNow: "也在查看此笔记本：{{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
