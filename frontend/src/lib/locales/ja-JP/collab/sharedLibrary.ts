import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "自分のみ",
  sharedByYou: "自分が共有",
  sharedBy: "{{name}} さんが共有",
  privateToOwner: "所有者のみ",
  sharedWithEveryone: "全員に共有",
  publish: "全員に共有する",
  unpublish: "非公開にする",
  publishNamed: "{{name}} を全員に共有",
  unpublishNamed: "{{name}} を非公開にする",
  copy: "コピー",
  copyNamed: "{{name}} を自分用にコピー",
  publishedToast: "このインスタンスの全員に共有されました",
  unpublishedToast: "非公開になりました（自分だけが見られます）",
  copiedToast: "{{name}} としてコピーしました（自分だけが見られます）",
} satisfies TranslationShape['collab']['sharedLibrary'];
