import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "拒否",
  telegramLinks: {
    title: "Telegram ユーザーごとのアカウント",
    description: "アカウントがある間、ボットは許可された各 Telegram ユーザーに、そのユーザーにリンクされたアカウントとして応答します。使えるのはそのアカウントのノートブックと権限だけです。リンクのない許可済み ID は拒否されます。",
    telegramId: "Telegram ID {{id}}",
    account: "アカウント",
    choose: "アカウントを選択",
    notLinkedOption: "未リンク",
    notLinked: "未リンク: 拒否",
    disabled: "アカウント無効: 拒否",
    unlink: "リンクを解除",
    linked: "リンクを保存しました。",
    linkFailed: "リンクを保存できませんでした。",
    unlinked: "リンクを解除しました。",
    unlinkFailed: "リンクを解除できませんでした。",
    noAllowed: "Telegram ユーザー ID を許可リストに追加して保存し、それぞれをアカウントにリンクしてください。",
    noAccounts: "まだアカウントが設定されていないため、ボットはインスタンス全体として動作します。",
  },
} satisfies TranslationShape['collab']['jobs'];
