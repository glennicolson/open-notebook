import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Вы",
  connecting: "Подключение к совместной сессии…",
  reconnecting: "Соединение потеряно — переподключение. Ваши изменения сохранены.",
  onlyYou: "Редактируете только вы",
  editingWith: "Также редактируют: {{count}}",
  editorLabel: "Текст заметки, редактируется совместно",
  viewingNow: "Этот блокнот также просматривают: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
