import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Solo tú",
  sharedByYou: "Compartido por ti",
  sharedBy: "Compartido por {{name}}",
  privateToOwner: "Privado para su propietario",
  sharedWithEveryone: "Compartido con todos",
  publish: "Compartir con todos",
  unpublish: "Hacer privado",
  publishNamed: "Compartir {{name}} con todos",
  unpublishNamed: "Hacer privado {{name}}",
  copy: "Copiar",
  copyNamed: "Copiar {{name}} como tuyo",
  publishedToast: "Ahora se comparte con todos en esta instancia",
  unpublishedToast: "Ahora es privado: solo tú puedes verlo",
  copiedToast: "Copiado como {{name}}, privado para ti",
} satisfies TranslationShape['collab']['sharedLibrary'];
