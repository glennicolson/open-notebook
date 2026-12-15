import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "僅自己",
  sharedByYou: "由你分享",
  sharedBy: "由 {{name}} 分享",
  privateToOwner: "僅擁有者可見",
  sharedWithEveryone: "已與所有人分享",
  publish: "與所有人分享",
  unpublish: "設為私人",
  publishNamed: "與所有人分享 {{name}}",
  unpublishNamed: "將 {{name}} 設為私人",
  copy: "複製",
  copyNamed: "將 {{name}} 複製為自己的",
  publishedToast: "現已與此執行個體上的所有人分享",
  unpublishedToast: "現為私人：只有你看得到",
  copiedToast: "已複製為 {{name}}，僅你可見",
} satisfies TranslationShape['collab']['sharedLibrary'];
