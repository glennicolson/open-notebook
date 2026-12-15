import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Tu",
  connecting: "Accesso alla sessione dal vivo…",
  reconnecting: "Connessione persa: riconnessione in corso. Le tue modifiche sono conservate.",
  onlyYou: "Stai modificando solo tu",
  editingWith: "Stanno modificando anche: {{count}}",
  editorLabel: "Testo della nota, modificato dal vivo",
  viewingNow: "Stanno guardando anche questo quaderno: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
