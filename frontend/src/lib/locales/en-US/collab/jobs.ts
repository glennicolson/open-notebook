// Collab batch strings: jobs. Kept in its own file so parallel work does not collide.
// Who scheduled jobs and the Telegram bot act as (ADR-045).
export const jobs = {
  statusRefused: "Refused",
  telegramLinks: {
    title: "Account for each Telegram user",
    description: "While accounts exist, the bot answers each allowed Telegram user as the account linked to them, with that account's notebooks and permissions only. An allowed id without a link is refused.",
    telegramId: "Telegram id {{id}}",
    account: "Account",
    choose: "Choose an account",
    notLinkedOption: "Not linked",
    notLinked: "Not linked: refused",
    disabled: "Account disabled: refused",
    unlink: "Remove link",
    linked: "Link saved.",
    linkFailed: "Could not save the link.",
    unlinked: "Link removed.",
    unlinkFailed: "Could not remove the link.",
    noAllowed: "Add Telegram user ids to the allow-list and save, then link each one to an account.",
    noAccounts: "No accounts are set up yet, so the bot acts for the whole instance.",
  },
};
