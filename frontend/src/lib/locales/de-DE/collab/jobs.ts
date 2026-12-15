import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Abgelehnt",
  telegramLinks: {
    title: "Konto für jeden Telegram-Nutzer",
    description: "Solange es Konten gibt, antwortet der Bot jedem erlaubten Telegram-Nutzer als das mit ihm verknüpfte Konto – nur mit dessen Notizbüchern und Berechtigungen. Eine erlaubte ID ohne Verknüpfung wird abgelehnt.",
    telegramId: "Telegram-ID {{id}}",
    account: "Konto",
    choose: "Konto auswählen",
    notLinkedOption: "Nicht verknüpft",
    notLinked: "Nicht verknüpft: abgelehnt",
    disabled: "Konto deaktiviert: abgelehnt",
    unlink: "Verknüpfung entfernen",
    linked: "Verknüpfung gespeichert.",
    linkFailed: "Die Verknüpfung konnte nicht gespeichert werden.",
    unlinked: "Verknüpfung entfernt.",
    unlinkFailed: "Die Verknüpfung konnte nicht entfernt werden.",
    noAllowed: "Füge Telegram-Nutzer-IDs zur Erlaubnisliste hinzu und speichere, dann verknüpfe jede mit einem Konto.",
    noAccounts: "Es sind noch keine Konten eingerichtet, daher handelt der Bot für die ganze Instanz.",
  },
} satisfies TranslationShape['collab']['jobs'];
