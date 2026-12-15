# Sharing Agents, Transformations, Artifact Types and Podcast Profiles

With user accounts, the things you build to work with your notebooks are your own until you choose to share them:

- custom **agents** ([Agents](agents.md)),
- **transformations** ([Transformations](transformations.md)),
- **artifact types** ([Studio Artifacts](studio-artifacts.md)),
- **podcast profiles**: episode profiles and speaker profiles ([Creating Podcasts](creating-podcasts.md)).

Each of these items has an owner and is either **private** (only its owner sees and uses it) or **shared with everyone** on this instance.

## Who can do what

| | Owner | Others (editor or viewer) | Admin |
|---|---|---|---|
| See and use a private item | yes | no: it does not show up anywhere | yes (to look after the instance) |
| See and use a shared item | yes | yes | yes |
| Edit or delete | yes | no | items nobody owns; may delete or unpublish any item |
| Share or make private | yes | no | may make any item private again, never share someone's private item |
| Copy | — | editors: yes, a private copy of a shared item | yes |

- **Editors and admins** can create their own items. A new item is **private**.
- **Viewers** use shared items but do not create or copy them.
- **Using** an item means running a transformation (also as an automatic transformation on new sources), running an agent, generating an artifact of a type, or generating a podcast with a profile. Someone else's private item is refused everywhere, also through the API, MCP tools and bundle export.
- Items that existed before accounts, and the built-in ones, are owned by nobody and shared with everyone; admins edit them. Agents someone made with an account before this change stay private to their author, as they were.
- Without accounts (a single shared login, or no login) everything is shared and nothing changes for you.

## Sharing an item

On the Transformations, Artifact Types, Agents and Podcasts → Templates pages, each item shows a badge:

- **Only you**: private, yours.
- **Shared by you**: yours, shared with everyone.
- **Shared by *name***: someone else's, shared with everyone.
- **Shared with everyone**: an item owned by nobody (built-in, or made before accounts).

On your own items, **Share with everyone** publishes the item; **Make private** takes it back. People who were using it can no longer run it after you make it private, and automatic transformations you shared stop running on their new sources.

## Copying an item

On someone else's shared item, **Copy** makes a private copy that is yours: you can change it, share it, or delete it, and the original's owner keeps theirs. The copy remembers which item it came from. For podcast profiles, **Duplicate** in the profile's menu does the same.

## Good to know

- Item names (the name of a transformation, the identifier of an artifact type, the name of a profile) are unique on the whole instance. If a name is taken, also by someone's private item, pick another one.
- Every share, unshare and copy is recorded in the audit log (Settings → Users → Audit log), without the item's contents.
