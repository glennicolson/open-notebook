import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Refusé",
  telegramLinks: {
    title: "Compte de chaque utilisateur Telegram",
    description: "Tant que des comptes existent, le bot répond à chaque utilisateur Telegram autorisé en tant que compte qui lui est lié, avec uniquement les carnets et les droits de ce compte. Un identifiant autorisé sans lien est refusé.",
    telegramId: "Identifiant Telegram {{id}}",
    account: "Compte",
    choose: "Choisir un compte",
    notLinkedOption: "Non lié",
    notLinked: "Non lié : refusé",
    disabled: "Compte désactivé : refusé",
    unlink: "Supprimer le lien",
    linked: "Lien enregistré.",
    linkFailed: "Impossible d'enregistrer le lien.",
    unlinked: "Lien supprimé.",
    unlinkFailed: "Impossible de supprimer le lien.",
    noAllowed: "Ajoutez des identifiants Telegram à la liste autorisée et enregistrez, puis liez chacun à un compte.",
    noAccounts: "Aucun compte n'est encore configuré : le bot agit donc pour toute l'instance.",
  },
} satisfies TranslationShape['collab']['jobs'];
