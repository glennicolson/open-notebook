import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "আপনি",
  connecting: "লাইভ সেশনে যোগ দেওয়া হচ্ছে…",
  reconnecting: "সংযোগ বিচ্ছিন্ন — আবার সংযোগ করা হচ্ছে। আপনার পরিবর্তনগুলি রাখা আছে।",
  onlyYou: "শুধু আপনিই সম্পাদনা করছেন",
  editingWith: "আরও সম্পাদনা করছেন: {{count}}",
  editorLabel: "নোটের লেখা, লাইভ সম্পাদনা",
  viewingNow: "এই নোটবুকটি আরও দেখছেন: {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
