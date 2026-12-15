import type { TranslationShape } from '../../en-US';

export const sharedLibrary = {
  onlyYou: "Vous seul",
  sharedByYou: "Partagé par vous",
  sharedBy: "Partagé par {{name}}",
  privateToOwner: "Privé pour son propriétaire",
  sharedWithEveryone: "Partagé avec tout le monde",
  publish: "Partager avec tout le monde",
  unpublish: "Rendre privé",
  publishNamed: "Partager {{name}} avec tout le monde",
  unpublishNamed: "Rendre {{name}} privé",
  copy: "Copier",
  copyNamed: "Copier {{name}} pour vous",
  publishedToast: "Désormais partagé avec tout le monde sur cette instance",
  unpublishedToast: "Désormais privé : vous seul pouvez le voir",
  copiedToast: "Copié sous le nom {{name}}, privé pour vous",
} satisfies TranslationShape['collab']['sharedLibrary'];
