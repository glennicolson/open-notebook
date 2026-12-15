import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Rechazado",
  telegramLinks: {
    title: "Cuenta de cada usuario de Telegram",
    description: "Mientras existan cuentas, el bot responde a cada usuario de Telegram permitido como la cuenta vinculada a él, solo con los cuadernos y permisos de esa cuenta. Un id permitido sin vínculo se rechaza.",
    telegramId: "Id de Telegram {{id}}",
    account: "Cuenta",
    choose: "Elige una cuenta",
    notLinkedOption: "Sin vincular",
    notLinked: "Sin vincular: rechazado",
    disabled: "Cuenta desactivada: rechazado",
    unlink: "Quitar vínculo",
    linked: "Vínculo guardado.",
    linkFailed: "No se pudo guardar el vínculo.",
    unlinked: "Vínculo quitado.",
    unlinkFailed: "No se pudo quitar el vínculo.",
    noAllowed: "Añade ids de usuario de Telegram a la lista de permitidos y guarda; después vincula cada uno a una cuenta.",
    noAccounts: "Aún no hay cuentas configuradas, así que el bot actúa para toda la instancia.",
  },
} satisfies TranslationShape['collab']['jobs'];
