# open-notebook.el

An Emacs client for a self-hosted [Open Notebook](../../README.md) server. You can send text, buffers and URLs to a notebook, and ask your library or one notebook questions. Answers come back with numbered citations that open the cited source in your browser.

Requires Emacs 28.1 or later. It uses only built-in libraries (`url`, `json`, `auth-source`, `seq`, `subr-x`, plus `tabulated-list`, `button` and `thingatpt`). It talks only to the server you configure.

## Install

With `package-vc-install` (Emacs 29+), from a clone or a Git URL of the repository:

```elisp
;; From a local clone of the repository:
(package-vc-install-from-checkout "/path/to/open-notebook/clients/emacs" "open-notebook")
```

Or put the folder on your `load-path`:

```elisp
(add-to-list 'load-path "/path/to/open-notebook/clients/emacs")
(require 'open-notebook)
```

If the repository is published as a Git remote, `package-vc-install` also works with `:lisp-dir`:

```elisp
(package-vc-install
 '(open-notebook :url "https://git.example.com/you/open-notebook.git"
                 :lisp-dir "clients/emacs"
                 :main-file "open-notebook.el"))
```

## Configure

```elisp
(setq open-notebook-server-url "https://notebook.example.com") ; or "http://localhost:8502"
(open-notebook-mode 1) ; optional: bind the commands under C-c n
```

The server URL is the Open Notebook web app. The bare API address (`http://localhost:5055`) works too, and trailing slashes or a trailing `/api` are ignored.

### Access key

Create an access key in Open Notebook under **Settings → Access keys**. Store it with `auth-source`, preferably in the encrypted `~/.authinfo.gpg`. The host is the host of `open-notebook-server-url` and the login is `open-notebook`:

```
machine notebook.example.com login open-notebook password onk_your_key_here
```

For a local server use `machine localhost login open-notebook password onk_...`. Add `port 8502` if you run several servers on the same host.

As a fallback you can set `open-notebook-access-key`. This is **less safe**: the key then sits in plain text in your init file or `custom-file`. If your server has no login, you need no key.

## Commands

| Command | Key with `open-notebook-mode` | What it does |
|---|---|---|
| `open-notebook-list-notebooks` | `C-c n l` | Table of notebooks (name, sources, notes, updated). `RET` makes the notebook at point the default (`C-u RET` also saves it with Customize), `o` opens it in the browser, `a` asks about it, `g` reloads. |
| `open-notebook-send-region` | `C-c n r` | Adds the active region as a text source. Prompts for a title (default: buffer name) and a notebook (default: last used, then the default notebook). |
| `open-notebook-send-buffer` | `C-c n b` | Adds the buffer (its accessible part) as a text source titled with the buffer name; `C-u` prompts for the title. |
| `open-notebook-send-url` | `C-c n u` | Adds a web page. Prompts for the URL, defaulting to the URL at point. |
| `open-notebook-ask` | `C-c n a` | Prompts for a question and a scope (whole library or one notebook), asks asynchronously and shows the answer in `*Open Notebook*`. |
| `open-notebook-ask-and-insert` | `C-c n i` | Same question flow, but inserts the answer at point, with numbered citation links and a source list. Org links in Org buffers, Markdown elsewhere. |
| `open-notebook-ping` | `C-c n p` | Tests the server URL and key. |

`C-c` followed by a letter is reserved for users, which is why these bindings only exist when you turn on `open-notebook-mode`. To use another prefix, bind `open-notebook-command-map` yourself, e.g. `(global-set-key (kbd "C-c o") open-notebook-command-map)`.

### The answer buffer

Each citation marker from the server (`[source:…]`, `[note:…]`) becomes a numbered button such as `[1]`. `RET` or a click on it opens the cited item (`<server>/sources/…` or `<server>/notebooks/…`) with `browse-url`. A numbered **Sources** list follows the answer.

Keys: `TAB` / `S-TAB` move between buttons, `w` copies the answer as Markdown (with citation links and the source list), `g` asks the same question again, `q` closes the window.

Answers can take from a few seconds to a couple of minutes. The echo area shows progress, and the request gives up after `open-notebook-ask-timeout` seconds (default 200).

### Errors

- `401`: the access key is missing, invalid or revoked. Check your `auth-source` entry.
- `429`: the server is rate limiting. The message shows the `Retry-After` delay.
- Connection problems: the message names the server URL that was tried.

## Tests

Pure helpers (URL handling, citation conversion, error messages, JSON) have ERT tests. Run them from this folder:

```sh
emacs -Q --batch -l ert -l open-notebook.el -l test/open-notebook-test.el -f ert-run-tests-batch-and-exit
```

The tests need no network access.
