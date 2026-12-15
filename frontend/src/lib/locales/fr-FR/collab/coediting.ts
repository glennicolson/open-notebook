import type { TranslationShape } from '../../en-US';

export const coediting = {
  you: "Vous",
  connecting: "Connexion à la session en direct…",
  reconnecting: "Connexion perdue — reconnexion en cours. Vos modifications sont conservées.",
  onlyYou: "Vous êtes seul à modifier",
  editingWith: "Modifient aussi : {{count}}",
  editorLabel: "Texte de la note, modifié en direct",
  viewingNow: "Consultent aussi ce carnet : {{names}}",
  andMore: "+{{count}}",
} satisfies TranslationShape['collab']['coediting'];
