import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Només tu",
  sharedByYou: "Compartit per tu",
  sharedBy: "Compartit per {{name}}",
  privateToOwner: "Privat per al propietari",
  sharedWithEveryone: "Compartit amb tothom",
  publish: "Compartir amb tothom",
  unpublish: "Fer privat",
  publishNamed: "Compartir {{name}} amb tothom",
  unpublishNamed: "Fer privat {{name}}",
  copy: "Copiar",
  copyNamed: "Copiar {{name}} com a teu",
  publishedToast: "Ara es comparteix amb tothom en aquesta instància",
  unpublishedToast: "Ara és privat: només tu el pots veure",
  copiedToast: "Copiat com a {{name}}, privat per a tu",
} satisfies TranslationShape['collab']['sharedLibrary'];
