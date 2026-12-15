import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "仅自己",
  sharedByYou: "由你共享",
  sharedBy: "由 {{name}} 共享",
  privateToOwner: "仅所有者可见",
  sharedWithEveryone: "已与所有人共享",
  publish: "与所有人共享",
  unpublish: "设为私有",
  publishNamed: "与所有人共享 {{name}}",
  unpublishNamed: "将 {{name}} 设为私有",
  copy: "复制",
  copyNamed: "将 {{name}} 复制为自己的",
  publishedToast: "现已与此实例上的所有人共享",
  unpublishedToast: "现为私有：只有你能看到",
  copiedToast: "已复制为 {{name}}，仅你可见",
} satisfies TranslationShape['collab']['sharedLibrary'];
