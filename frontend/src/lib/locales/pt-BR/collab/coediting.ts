import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Você",
  connecting: "Entrando na sessão ao vivo…",
  reconnecting: "Conexão perdida — reconectando. Suas alterações foram mantidas.",
  onlyYou: "Só você está editando",
  editingWith: "Também editando: {{count}}",
  editorLabel: "Texto da nota, editado ao vivo",
  viewingNow: "Também estão vendo este caderno: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
