import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Recusado",
  telegramLinks: {
    title: "Conta de cada usuário do Telegram",
    description: "Enquanto houver contas, o bot responde a cada usuário do Telegram permitido como a conta vinculada a ele, apenas com os cadernos e permissões dessa conta. Um id permitido sem vínculo é recusado.",
    telegramId: "Id do Telegram {{id}}",
    account: "Conta",
    choose: "Escolha uma conta",
    notLinkedOption: "Não vinculado",
    notLinked: "Não vinculado: recusado",
    disabled: "Conta desativada: recusado",
    unlink: "Remover vínculo",
    linked: "Vínculo salvo.",
    linkFailed: "Não foi possível salvar o vínculo.",
    unlinked: "Vínculo removido.",
    unlinkFailed: "Não foi possível remover o vínculo.",
    noAllowed: "Adicione ids de usuário do Telegram à lista de permitidos e salve; depois vincule cada um a uma conta.",
    noAccounts: "Ainda não há contas configuradas, então o bot age pela instância inteira.",
  },
} satisfies TranslationShape['collab']['jobs'];
