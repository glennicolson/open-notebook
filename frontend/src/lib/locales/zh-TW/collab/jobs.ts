import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "已拒絕",
  telegramLinks: {
    title: "每個 Telegram 使用者對應的帳號",
    description: "只要存在帳號，機器人就會以與每個允許的 Telegram 使用者連結的帳號身分回覆，只能使用該帳號的筆記本和權限。沒有連結的允許 ID 會被拒絕。",
    telegramId: "Telegram ID {{id}}",
    account: "帳號",
    choose: "選擇帳號",
    notLinkedOption: "未連結",
    notLinked: "未連結：已拒絕",
    disabled: "帳號已停用：已拒絕",
    unlink: "移除連結",
    linked: "連結已儲存。",
    linkFailed: "無法儲存連結。",
    unlinked: "連結已移除。",
    unlinkFailed: "無法移除連結。",
    noAllowed: "先將 Telegram 使用者 ID 加入允許清單並儲存，然後為每個 ID 連結一個帳號。",
    noAccounts: "尚未設定任何帳號，因此機器人代表整個執行個體運作。",
  },
} satisfies TranslationShape['collab']['jobs'];
