import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Yalnızca siz",
  sharedByYou: "Sizin paylaştığınız",
  sharedBy: "{{name}} paylaştı",
  privateToOwner: "Yalnızca sahibine özel",
  sharedWithEveryone: "Herkesle paylaşıldı",
  publish: "Herkesle paylaş",
  unpublish: "Özel yap",
  publishNamed: "{{name}} öğesini herkesle paylaş",
  unpublishNamed: "{{name}} öğesini özel yap",
  copy: "Kopyala",
  copyNamed: "{{name}} öğesini kendinize kopyalayın",
  publishedToast: "Artık bu sunucudaki herkesle paylaşılıyor",
  unpublishedToast: "Artık özel: yalnızca siz görebilirsiniz",
  copiedToast: "{{name}} olarak kopyalandı, size özel",
} satisfies TranslationShape['collab']['sharedLibrary'];
