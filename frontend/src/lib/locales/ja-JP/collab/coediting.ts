import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "あなた",
  connecting: "ライブセッションに参加しています…",
  reconnecting: "接続が切れました。再接続しています。変更は保持されます。",
  onlyYou: "編集しているのはあなただけです",
  editingWith: "ほかに編集中: {{count}}人",
  editorLabel: "ノートの本文（ライブ編集）",
  viewingNow: "このノートブックを閲覧中: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
