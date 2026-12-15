import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Só você",
  sharedByYou: "Compartilhado por você",
  sharedBy: "Compartilhado por {{name}}",
  privateToOwner: "Privado para o dono",
  sharedWithEveryone: "Compartilhado com todos",
  publish: "Compartilhar com todos",
  unpublish: "Tornar privado",
  publishNamed: "Compartilhar {{name}} com todos",
  unpublishNamed: "Tornar {{name}} privado",
  copy: "Copiar",
  copyNamed: "Copiar {{name}} para você",
  publishedToast: "Agora compartilhado com todos nesta instância",
  unpublishedToast: "Agora é privado: só você pode ver",
  copiedToast: "Copiado como {{name}}, privado para você",
} satisfies TranslationShape['collab']['sharedLibrary'];
