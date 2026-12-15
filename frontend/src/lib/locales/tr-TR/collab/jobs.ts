import type { TranslationShape } from '../../en-US';

export const jobs = {
  statusRefused: "Reddedildi",
  telegramLinks: {
    title: "Her Telegram kullanıcısının hesabı",
    description: "Hesaplar varken bot, izin verilen her Telegram kullanıcısına ona bağlı hesap olarak, yalnızca o hesabın defterleri ve izinleriyle yanıt verir. Bağlantısı olmayan izinli bir kimlik reddedilir.",
    telegramId: "Telegram kimliği {{id}}",
    account: "Hesap",
    choose: "Bir hesap seçin",
    notLinkedOption: "Bağlı değil",
    notLinked: "Bağlı değil: reddedildi",
    disabled: "Hesap devre dışı: reddedildi",
    unlink: "Bağlantıyı kaldır",
    linked: "Bağlantı kaydedildi.",
    linkFailed: "Bağlantı kaydedilemedi.",
    unlinked: "Bağlantı kaldırıldı.",
    unlinkFailed: "Bağlantı kaldırılamadı.",
    noAllowed: "Telegram kullanıcı kimliklerini izin listesine ekleyip kaydedin, ardından her birini bir hesaba bağlayın.",
    noAccounts: "Henüz hesap ayarlanmadı, bu yüzden bot tüm örnek adına çalışıyor.",
  },
} satisfies TranslationShape['collab']['jobs'];
