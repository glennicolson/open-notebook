import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "শুধু আপনি",
  sharedByYou: "আপনি শেয়ার করেছেন",
  sharedBy: "{{name}} শেয়ার করেছেন",
  privateToOwner: "শুধু মালিকের জন্য",
  sharedWithEveryone: "সবার সঙ্গে শেয়ার করা",
  publish: "সবার সঙ্গে শেয়ার করুন",
  unpublish: "ব্যক্তিগত করুন",
  publishNamed: "{{name}} সবার সঙ্গে শেয়ার করুন",
  unpublishNamed: "{{name}} ব্যক্তিগত করুন",
  copy: "কপি",
  copyNamed: "{{name}} নিজের জন্য কপি করুন",
  publishedToast: "এখন এই ইনস্ট্যান্সের সবার সঙ্গে শেয়ার করা হয়েছে",
  unpublishedToast: "এখন ব্যক্তিগত: শুধু আপনি দেখতে পাবেন",
  copiedToast: "{{name}} নামে কপি করা হয়েছে, শুধু আপনার জন্য",
} satisfies TranslationShape['collab']['sharedLibrary'];
