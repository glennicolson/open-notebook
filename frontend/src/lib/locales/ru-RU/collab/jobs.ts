import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Отклонено",
  telegramLinks: {
    title: "Учётная запись для каждого пользователя Telegram",
    description: "Пока существуют учётные записи, бот отвечает каждому разрешённому пользователю Telegram от имени связанной с ним учётной записи — только с её блокнотами и правами. Разрешённый id без связи отклоняется.",
    telegramId: "Telegram id {{id}}",
    account: "Учётная запись",
    choose: "Выберите учётную запись",
    notLinkedOption: "Не связан",
    notLinked: "Не связан: отклонено",
    disabled: "Учётная запись отключена: отклонено",
    unlink: "Удалить связь",
    linked: "Связь сохранена.",
    linkFailed: "Не удалось сохранить связь.",
    unlinked: "Связь удалена.",
    unlinkFailed: "Не удалось удалить связь.",
    noAllowed: "Добавьте id пользователей Telegram в список разрешённых и сохраните, затем свяжите каждый с учётной записью.",
    noAccounts: "Учётные записи ещё не настроены, поэтому бот действует от имени всего экземпляра.",
  },
} satisfies TranslationShape['collab']['jobs'];
