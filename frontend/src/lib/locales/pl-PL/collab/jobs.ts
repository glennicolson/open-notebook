import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Odrzucono",
  telegramLinks: {
    title: "Konto każdego użytkownika Telegrama",
    description: "Dopóki istnieją konta, bot odpowiada każdemu dozwolonemu użytkownikowi Telegrama jako powiązane z nim konto, tylko z notatnikami i uprawnieniami tego konta. Dozwolony identyfikator bez powiązania jest odrzucany.",
    telegramId: "Identyfikator Telegrama {{id}}",
    account: "Konto",
    choose: "Wybierz konto",
    notLinkedOption: "Niepowiązane",
    notLinked: "Niepowiązane: odrzucono",
    disabled: "Konto wyłączone: odrzucono",
    unlink: "Usuń powiązanie",
    linked: "Powiązanie zapisane.",
    linkFailed: "Nie udało się zapisać powiązania.",
    unlinked: "Powiązanie usunięte.",
    unlinkFailed: "Nie udało się usunąć powiązania.",
    noAllowed: "Dodaj identyfikatory użytkowników Telegrama do listy dozwolonych i zapisz, a potem powiąż każdy z kontem.",
    noAccounts: "Nie skonfigurowano jeszcze żadnych kont, więc bot działa w imieniu całej instancji.",
  },
} satisfies TranslationShape['collab']['jobs'];
