import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Rebutjat",
  telegramLinks: {
    title: "Compte de cada usuari de Telegram",
    description: "Mentre hi hagi comptes, el bot respon a cada usuari de Telegram permès com el compte que té vinculat, només amb les llibretes i els permisos d'aquest compte. Un id permès sense vincle es rebutja.",
    telegramId: "Id de Telegram {{id}}",
    account: "Compte",
    choose: "Tria un compte",
    notLinkedOption: "Sense vincular",
    notLinked: "Sense vincular: rebutjat",
    disabled: "Compte desactivat: rebutjat",
    unlink: "Treu el vincle",
    linked: "Vincle desat.",
    linkFailed: "No s'ha pogut desar el vincle.",
    unlinked: "Vincle tret.",
    unlinkFailed: "No s'ha pogut treure el vincle.",
    noAllowed: "Afegeix ids d'usuari de Telegram a la llista de permesos i desa; després vincula cadascun a un compte.",
    noAccounts: "Encara no hi ha comptes configurats, així que el bot actua per a tota la instància.",
  },
} satisfies TranslationShape['collab']['jobs'];
