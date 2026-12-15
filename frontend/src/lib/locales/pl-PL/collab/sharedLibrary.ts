import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Tylko ty",
  sharedByYou: "Udostępnione przez ciebie",
  sharedBy: "Udostępnione przez {{name}}",
  privateToOwner: "Prywatne dla właściciela",
  sharedWithEveryone: "Udostępnione wszystkim",
  publish: "Udostępnij wszystkim",
  unpublish: "Ustaw jako prywatne",
  publishNamed: "Udostępnij {{name}} wszystkim",
  unpublishNamed: "Ustaw {{name}} jako prywatne",
  copy: "Kopiuj",
  copyNamed: "Skopiuj {{name}} dla siebie",
  publishedToast: "Teraz udostępnione wszystkim w tej instancji",
  unpublishedToast: "Teraz prywatne: widzisz to tylko ty",
  copiedToast: "Skopiowano jako {{name}}, prywatne dla ciebie",
} satisfies TranslationShape['collab']['sharedLibrary'];
