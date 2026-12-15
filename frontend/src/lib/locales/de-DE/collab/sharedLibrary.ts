import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Nur du",
  sharedByYou: "Von dir geteilt",
  sharedBy: "Geteilt von {{name}}",
  privateToOwner: "Privat für den Eigentümer",
  sharedWithEveryone: "Mit allen geteilt",
  publish: "Mit allen teilen",
  unpublish: "Privat machen",
  publishNamed: "{{name}} mit allen teilen",
  unpublishNamed: "{{name}} privat machen",
  copy: "Kopieren",
  copyNamed: "{{name}} als eigene Kopie übernehmen",
  publishedToast: "Jetzt mit allen auf dieser Instanz geteilt",
  unpublishedToast: "Jetzt privat: Nur du siehst es",
  copiedToast: "Kopiert als {{name}}, privat für dich",
} satisfies TranslationShape['collab']['sharedLibrary'];
