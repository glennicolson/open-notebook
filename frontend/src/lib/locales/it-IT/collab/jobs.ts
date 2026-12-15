import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Rifiutato",
  telegramLinks: {
    title: "Account di ogni utente Telegram",
    description: "Finché esistono account, il bot risponde a ogni utente Telegram consentito come l'account collegato a lui, solo con i quaderni e i permessi di quell'account. Un id consentito senza collegamento viene rifiutato.",
    telegramId: "Id Telegram {{id}}",
    account: "Account",
    choose: "Scegli un account",
    notLinkedOption: "Non collegato",
    notLinked: "Non collegato: rifiutato",
    disabled: "Account disattivato: rifiutato",
    unlink: "Rimuovi collegamento",
    linked: "Collegamento salvato.",
    linkFailed: "Impossibile salvare il collegamento.",
    unlinked: "Collegamento rimosso.",
    unlinkFailed: "Impossibile rimuovere il collegamento.",
    noAllowed: "Aggiungi gli id utente Telegram all'elenco consentiti e salva, poi collega ciascuno a un account.",
    noAccounts: "Non ci sono ancora account configurati, quindi il bot agisce per l'intera istanza.",
  },
} satisfies TranslationShape['collab']['jobs'];
