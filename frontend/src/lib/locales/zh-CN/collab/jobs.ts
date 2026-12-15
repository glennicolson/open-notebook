import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "已拒绝",
  telegramLinks: {
    title: "每个 Telegram 用户对应的账户",
    description: "只要存在账户，机器人就会以与每个允许的 Telegram 用户关联的账户身份回复，只能使用该账户的笔记本和权限。没有关联的允许 ID 会被拒绝。",
    telegramId: "Telegram ID {{id}}",
    account: "账户",
    choose: "选择账户",
    notLinkedOption: "未关联",
    notLinked: "未关联：已拒绝",
    disabled: "账户已停用：已拒绝",
    unlink: "移除关联",
    linked: "关联已保存。",
    linkFailed: "无法保存关联。",
    unlinked: "关联已移除。",
    unlinkFailed: "无法移除关联。",
    noAllowed: "先将 Telegram 用户 ID 添加到允许列表并保存，然后为每个 ID 关联一个账户。",
    noAccounts: "尚未设置任何账户，因此机器人代表整个实例运行。",
  },
} satisfies TranslationShape['collab']['jobs'];
