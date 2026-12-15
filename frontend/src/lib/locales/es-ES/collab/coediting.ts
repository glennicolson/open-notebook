import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Tú",
  connecting: "Uniéndose a la sesión en directo…",
  reconnecting: "Se perdió la conexión: reconectando. Tus cambios se conservan.",
  onlyYou: "Solo tú estás editando",
  editingWith: "También editando: {{count}}",
  editorLabel: "Texto de la nota, editado en directo",
  viewingNow: "También están viendo este cuaderno: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
