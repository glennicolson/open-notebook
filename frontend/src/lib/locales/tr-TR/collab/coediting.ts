import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Sen",
  connecting: "Canlı oturuma katılınıyor…",
  reconnecting: "Bağlantı koptu — yeniden bağlanılıyor. Değişikliklerin korunuyor.",
  onlyYou: "Yalnızca sen düzenliyorsun",
  editingWith: "Düzenleyen diğer kişiler: {{count}}",
  editorLabel: "Not metni, canlı düzenleniyor",
  viewingNow: "Bu not defterini görüntüleyen diğer kişiler: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
