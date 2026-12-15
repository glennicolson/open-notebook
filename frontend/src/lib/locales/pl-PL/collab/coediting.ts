import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Ty",
  connecting: "Dołączanie do sesji na żywo…",
  reconnecting: "Utracono połączenie — ponowne łączenie. Twoje zmiany są zachowane.",
  onlyYou: "Edytujesz tylko ty",
  editingWith: "Edytują również: {{count}}",
  editorLabel: "Tekst notatki, edytowany na żywo",
  viewingNow: "Ten notatnik przeglądają również: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
