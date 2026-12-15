import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "你",
  connecting: "正在加入即時工作階段…",
  reconnecting: "連線中斷，正在重新連線。你的變更會保留。",
  onlyYou: "只有你在編輯",
  editingWith: "同時在編輯：{{count}} 人",
  editorLabel: "筆記內文（即時編輯）",
  viewingNow: "也在檢視此筆記本：{{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
