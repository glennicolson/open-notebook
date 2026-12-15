import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Solo tu",
  sharedByYou: "Condiviso da te",
  sharedBy: "Condiviso da {{name}}",
  privateToOwner: "Privato per il proprietario",
  sharedWithEveryone: "Condiviso con tutti",
  publish: "Condividi con tutti",
  unpublish: "Rendi privato",
  publishNamed: "Condividi {{name}} con tutti",
  unpublishNamed: "Rendi privato {{name}}",
  copy: "Copia",
  copyNamed: "Copia {{name}} come tuo",
  publishedToast: "Ora condiviso con tutti su questa istanza",
  unpublishedToast: "Ora è privato: solo tu puoi vederlo",
  copiedToast: "Copiato come {{name}}, privato per te",
} satisfies TranslationShape['collab']['sharedLibrary'];
