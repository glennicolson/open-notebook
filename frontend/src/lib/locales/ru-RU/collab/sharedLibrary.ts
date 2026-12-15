import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Только вы",
  sharedByYou: "Вы поделились",
  sharedBy: "Поделился(-ась) {{name}}",
  privateToOwner: "Доступно только владельцу",
  sharedWithEveryone: "Доступно всем",
  publish: "Поделиться со всеми",
  unpublish: "Сделать личным",
  publishNamed: "Поделиться «{{name}}» со всеми",
  unpublishNamed: "Сделать «{{name}}» личным",
  copy: "Копировать",
  copyNamed: "Скопировать «{{name}}» себе",
  publishedToast: "Теперь доступно всем на этом сервере",
  unpublishedToast: "Теперь личное: видите только вы",
  copiedToast: "Скопировано как «{{name}}», доступно только вам",
} satisfies TranslationShape['collab']['sharedLibrary'];
