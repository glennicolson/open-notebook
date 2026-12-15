;;; open-notebook.el --- Client for a self-hosted Open Notebook server  -*- lexical-binding: t; -*-

;; Copyright (C) 2026 Open Notebook contributors

;; Author: Open Notebook contributors
;; Version: 0.1.0
;; Package-Requires: ((emacs "28.1"))
;; Keywords: hypermedia, outlines, tools
;; SPDX-License-Identifier: MIT

;; This file is not part of GNU Emacs.

;;; Commentary:

;; Talk to a self-hosted Open Notebook server (a NotebookLM alternative)
;; from Emacs:
;;
;;   M-x open-notebook-list-notebooks   browse notebooks, RET sets the default
;;   M-x open-notebook-send-region      add the region as a text source
;;   M-x open-notebook-send-buffer      add the buffer as a text source
;;   M-x open-notebook-send-url         add a web page (default: URL at point)
;;   M-x open-notebook-ask              ask the library or one notebook;
;;                                      the answer opens in *Open Notebook*
;;   M-x open-notebook-ask-and-insert   insert the answer, with numbered
;;                                      citation links, at point
;;   M-x open-notebook-ping             test the connection
;;
;; Configure `open-notebook-server-url' and put the access key in
;; ~/.authinfo.gpg:
;;
;;   machine notebook.example.com login open-notebook password onk_...
;;
;; `open-notebook-mode' is an optional global minor mode that binds the
;; commands under the prefix C-c n.
;;
;; Only built-in libraries are used.

;;; Code:

(require 'url)
(require 'url-http)
(require 'url-util)
(require 'json)
(require 'auth-source)
(require 'seq)
(require 'subr-x)
(require 'button)
(require 'tabulated-list)
(require 'thingatpt)

(defvar url-http-response-status)
(defvar url-http-end-of-headers)

;;;; Customisation

(defgroup open-notebook nil
  "Client for a self-hosted Open Notebook server."
  :group 'applications
  :prefix "open-notebook-")

(defcustom open-notebook-server-url "http://localhost:8502"
  "Address of the Open Notebook web app (or its API).
For example \"https://notebook.example.com\" or \"http://localhost:8502\".
Requests go to SERVER/api/...; trailing slashes and a trailing /api
are ignored."
  :type 'string)

(defcustom open-notebook-access-key nil
  "Access key used when `auth-source' has none.
Less safe than `auth-source': the key ends up in plain text in your
init file or `custom-file'.  Prefer a line in ~/.authinfo.gpg:

  machine notebook.example.com login open-notebook password onk_..."
  :type '(choice (const :tag "Use auth-source only" nil)
                 (string :tag "Access key")))

(defcustom open-notebook-default-notebook nil
  "Id of the notebook offered first when sending content.
Set it with RET in `open-notebook-list-notebooks' (C-u RET saves it)."
  :type '(choice (const :tag "None" nil)
                 (string :tag "Notebook id")))

(defcustom open-notebook-ask-timeout 200
  "Seconds to wait for an answer from `open-notebook-ask'.
Answers can take a couple of minutes."
  :type 'integer)

(defcustom open-notebook-request-timeout 30
  "Seconds to wait for ordinary requests (listing, sending)."
  :type 'integer)

;;;; Internal state

(defconst open-notebook--max-question-chars 4000)
(defconst open-notebook--max-text-chars 2000000)
(defconst open-notebook--answer-buffer "*Open Notebook*")
(defconst open-notebook--notebooks-buffer "*Open Notebook: notebooks*")

(defvar open-notebook--last-notebook nil
  "Id of the notebook used by the last send command.")

(defvar open-notebook--last-scope nil
  "Id of the notebook used by the last question, or nil for the library.")

(defvar open-notebook--notebook-history nil)
(defvar open-notebook--question-history nil)

;;;; Pure helpers (covered by test/open-notebook-test.el)

(defun open-notebook--normalize-url (url)
  "Return URL without trailing slashes, query, fragment or trailing /api.
Add http:// for local hosts and https:// for others when the scheme is
missing.  Return \"\" for an empty URL."
  (let ((s (string-trim (or url ""))))
    (if (string-empty-p s)
        ""
      (unless (string-match-p "\\`[a-zA-Z][a-zA-Z0-9+.-]*://" s)
        (setq s (concat (if (string-match-p
                             "\\`\\(?:localhost\\|127\\.[0-9.]+\\|0\\.0\\.0\\.0\\|\\[::1\\]\\)\\(?:[:/]\\|\\'\\)"
                             s)
                            "http://"
                          "https://")
                        s)))
      (setq s (replace-regexp-in-string "[?#].*\\'" "" s))
      (setq s (replace-regexp-in-string "/+\\'" "" s))
      (let ((case-fold-search t))
        (setq s (replace-regexp-in-string "/api\\'" "" s)))
      (replace-regexp-in-string "/+\\'" "" s))))

(defun open-notebook--join-url (server path)
  "Join SERVER and PATH with exactly one slash.
An absolute http(s) PATH is returned unchanged."
  (cond
   ((string-match-p "\\`https?://" (or path "")) path)
   ((or (null path) (string-empty-p path)) (open-notebook--normalize-url server))
   (t (concat (open-notebook--normalize-url server)
              (if (string-prefix-p "/" path) "" "/")
              path))))

(defun open-notebook--notebook-url (server notebook-id)
  "Web link for NOTEBOOK-ID on SERVER."
  (open-notebook--join-url server (concat "/notebooks/" (url-hexify-string notebook-id))))

(defun open-notebook--markdown-url (url)
  "Escape URL for a Markdown link destination."
  (replace-regexp-in-string
   "[ ()<>]"
   (lambda (c) (format "%%%02X" (string-to-char c)))
   url t t))

(defun open-notebook--org-url (url)
  "Escape URL for an Org bracket link."
  (replace-regexp-in-string
   "[][]"
   (lambda (c) (format "%%%02X" (string-to-char c)))
   url t t))

(defun open-notebook--markdown-escape (text)
  "Escape TEXT for use as Markdown link text."
  (replace-regexp-in-string
   "[][\\]" (lambda (c) (concat "\\" c))
   (replace-regexp-in-string "[\r\n]+" " " text)
   t t))

(defun open-notebook--org-escape (text)
  "Make TEXT safe as an Org link description."
  (replace-regexp-in-string
   "]" ")"
   (replace-regexp-in-string
    "\\[" "("
    (replace-regexp-in-string "[\r\n]+" " " text))))

(defconst open-notebook--default-marker-kinds
  '("source" "note" "source_insight" "insight")
  "Citation marker prefixes, as in [source:abc] or [note:xyz].")

(defun open-notebook--citation-ref (citation)
  "Return the marker ref of CITATION (an alist)."
  (or (alist-get 'ref citation) (alist-get 'id citation)))

(defun open-notebook--marker-regexp (citations)
  "Regexp matching citation markers, allowing the kinds used by CITATIONS."
  (let ((kinds (copy-sequence open-notebook--default-marker-kinds)))
    (dolist (c citations)
      (let ((ref (open-notebook--citation-ref c)))
        (when (and (stringp ref) (string-match "\\`\\([a-z_]+\\):" ref))
          (let ((kind (match-string 1 ref)))
            (unless (member kind kinds) (push kind kinds))))))
    (let ((one (concat "\\(?:" (regexp-opt kinds) "\\):[^] \t\n,;]+")))
      (concat "\\[[ \t]*\\(" one "\\(?:[ \t]*[,;][ \t]*" one "\\)*\\)[ \t]*\\]"))))

(defun open-notebook--format-citation (source style)
  "Format numbered SOURCE (a plist) for STYLE.
STYLE is `button' (propertized \"[N]\" text), `markdown' or `org'."
  (let ((n (plist-get source :n))
        (url (plist-get source :url)))
    (pcase style
      ('markdown (if url
                     (format "[\\[%d\\]](%s)" n (open-notebook--markdown-url url))
                   (format "\\[%d\\]" n)))
      ('org (if url
                (format "[[[%s][%d]]]" (open-notebook--org-url url) n)
              (format "[%d]" n)))
      (_ (propertize (format "[%d]" n)
                     'open-notebook-n n
                     'open-notebook-url url)))))

(defun open-notebook--convert-markers (answer citations server &optional style)
  "Turn citation markers in ANSWER into numbered references.
CITATIONS is the list of citation alists returned by the server, SERVER
the server URL and STYLE one of `button' (default), `markdown' or `org'
\(see `open-notebook--format-citation').
Return (TEXT . SOURCES), where SOURCES is a list of plists with keys
:n :ref :title :url :notebooks, numbered in order of first appearance.
Citations the answer never mentions are appended to SOURCES."
  (let* ((style (or style 'button))
         (answer (or answer ""))
         (by-ref (make-hash-table :test 'equal))
         (numbers (make-hash-table :test 'equal))
         (sources nil)
         (count 0)
         (re (open-notebook--marker-regexp citations))
         (pos 0)
         (out nil)
         (case-fold-search nil))
    (dolist (c citations)
      (let ((ref (open-notebook--citation-ref c)))
        (when (and ref (not (gethash ref by-ref)))
          (puthash ref c by-ref))))
    (let ((register
           (lambda (ref)
             (or (gethash ref numbers)
                 (let* ((c (gethash ref by-ref))
                        (web-path (or (alist-get 'web_path c)
                                      (and (string-prefix-p "source:" ref)
                                           (concat "/sources/" (url-hexify-string ref)))))
                        (title (alist-get 'title c))
                        (source (list :n (setq count (1+ count))
                                      :ref ref
                                      :title (if (and (stringp title)
                                                      (not (string-empty-p (string-trim title))))
                                                 (string-trim title)
                                               ref)
                                      :url (and web-path (open-notebook--join-url server web-path))
                                      :notebooks (delq nil (mapcar (lambda (nb) (alist-get 'name nb))
                                                                   (alist-get 'notebooks c))))))
                   (push source sources)
                   (puthash ref source numbers)
                   source)))))
      (while (string-match re answer pos)
        (let ((mb (match-beginning 0))
              (me (match-end 0))
              (inner (match-string 1 answer)))
          (if (and (< me (length answer)) (eq (aref answer me) ?\())
              ;; Already a Markdown link: keep it as it is.
              (push (substring answer pos me) out)
            (push (substring answer pos mb) out)
            (dolist (ref (seq-uniq (split-string inner "[ \t]*[,;][ \t]*" t)))
              (push (open-notebook--format-citation (funcall register ref) style) out)))
          (setq pos me)))
      (push (substring answer pos) out)
      (dolist (c citations)
        (let ((ref (open-notebook--citation-ref c)))
          (when (and ref (not (gethash ref numbers)))
            (funcall register ref)))))
    (cons (apply #'concat (nreverse out)) (nreverse sources))))

(defun open-notebook--format-sources (sources style)
  "Return a numbered list of SOURCES as Markdown or Org text (STYLE)."
  (if (null sources)
      ""
    (concat
     (if (eq style 'org) "*Sources*\n\n" "**Sources**\n\n")
     (mapconcat
      (lambda (s)
        (let* ((title (plist-get s :title))
               (url (plist-get s :url))
               (nbs (plist-get s :notebooks))
               (label (cond
                       ((and url (eq style 'org))
                        (format "[[%s][%s]]" (open-notebook--org-url url) (open-notebook--org-escape title)))
                       (url
                        (format "[%s](%s)" (open-notebook--markdown-escape title)
                                (open-notebook--markdown-url url)))
                       ((eq style 'org) (open-notebook--org-escape title))
                       (t (open-notebook--markdown-escape title)))))
          (format "%d. %s%s" (plist-get s :n) label
                  (if nbs (format " (%s)" (string-join nbs ", ")) ""))))
      sources "\n")
     "\n")))

(defun open-notebook--answer-text (answer citations server style)
  "Return ANSWER with numbered CITATIONS and a source list, as STYLE text.
STYLE is `markdown' or `org'.  SERVER is the server URL."
  (let* ((conv (open-notebook--convert-markers answer citations server style))
         (body (string-trim (car conv)))
         (sources (cdr conv)))
    (concat body "\n"
            (if sources (concat "\n" (open-notebook--format-sources sources style)) ""))))

(defun open-notebook--describe-http-error (status detail &optional retry-after)
  "Return a readable message for HTTP STATUS with DETAIL and RETRY-AFTER seconds."
  (let ((suffix (if (and detail (not (string-empty-p detail))) (concat ": " detail) "")))
    (cond
     ((eql status 401)
      "the access key is missing, invalid or revoked (401); check auth-source or `open-notebook-access-key'")
     ((eql status 403) (format "the server refused the request (403)%s" suffix))
     ((eql status 404)
      (format "not found (404)%s; check that `open-notebook-server-url' points at Open Notebook" suffix))
     ((eql status 413) (format "the content is too large for the server (413)%s" suffix))
     ((eql status 429)
      (if retry-after
          (format "rate limited (429); try again in %d s" retry-after)
        "rate limited (429); try again shortly"))
     ((and (integerp status) (>= status 500)) (format "server error (%d)%s" status suffix))
     (t (format "request failed (%s)%s" status suffix)))))

(defun open-notebook--json-parse (string)
  "Parse JSON STRING into alists and lists; null and false become nil."
  (if (and (fboundp 'json-available-p) (json-available-p))
      (with-temp-buffer
        (insert string)
        (goto-char (point-min))
        (json-parse-buffer :object-type 'alist :array-type 'list
                           :null-object nil :false-object nil))
    (let ((json-object-type 'alist)
          (json-array-type 'list)
          (json-key-type 'symbol)
          (json-null nil)
          (json-false nil))
      (json-read-from-string string))))

(defun open-notebook--json-encode (object)
  "Encode OBJECT (a plist) as a UTF-8 JSON byte string."
  (let ((s (if (and (fboundp 'json-available-p) (json-available-p))
               (json-serialize object)
             (json-encode object))))
    (if (multibyte-string-p s) (encode-coding-string s 'utf-8 t) s)))

(defun open-notebook--error-detail (body)
  "Extract a readable message from an error response BODY."
  (let ((text (string-trim (or body ""))))
    (cond
     ((string-empty-p text) "")
     ((string-match-p "\\`<\\(?:!doctype\\|html\\)" (downcase text))
      "the server returned an HTML page")
     (t
      (let ((parsed (ignore-errors (open-notebook--json-parse text))))
        (if (and (consp parsed) (assq 'detail parsed))
            (let ((d (alist-get 'detail parsed)))
              (cond
               ((stringp d) d)
               ((listp d)
                (mapconcat (lambda (x)
                             (if (and (consp x) (alist-get 'msg x))
                                 (format "%s" (alist-get 'msg x))
                               (format "%S" x)))
                           d "; "))
               (t (format "%S" d))))
          (truncate-string-to-width text 200 nil nil "...")))))))

(defun open-notebook--parse-retry-after (value)
  "Return VALUE of a Retry-After header as seconds, or nil."
  (when (and (stringp value) (string-match "\\`[ \t]*\\([0-9]+\\)[ \t]*\\'" value))
    (string-to-number (match-string 1 value))))

;;;; HTTP

(defun open-notebook--server ()
  "Return the normalised server URL or signal a `user-error'."
  (let ((s (open-notebook--normalize-url open-notebook-server-url)))
    (when (string-empty-p s)
      (user-error "Set `open-notebook-server-url' first"))
    s))

(defun open-notebook--access-key ()
  "Return the access key from auth-source or `open-notebook-access-key'."
  (let* ((host (url-host (url-generic-parse-url (open-notebook--server))))
         (found (and host (car (auth-source-search :host host :user "open-notebook" :max 1))))
         (secret (plist-get found :secret))
         (secret (if (functionp secret) (funcall secret) secret)))
    (cond
     ((and (stringp secret) (not (string-empty-p secret))) secret)
     ((and (stringp open-notebook-access-key)
           (not (string-empty-p open-notebook-access-key)))
      open-notebook-access-key))))

(defun open-notebook--headers (raw has-body)
  "Request headers; RAW asks for text, HAS-BODY adds a JSON content type."
  (let ((key (open-notebook--access-key)))
    (append
     (list (cons "Accept" (if raw "text/markdown, text/plain, */*" "application/json")))
     (and has-body (list (cons "Content-Type" "application/json; charset=utf-8")))
     (and key (list (cons "Authorization" (concat "Bearer " key)))))))

(defun open-notebook--header-value (name)
  "Return the value of response header NAME in the current buffer."
  (save-excursion
    (goto-char (point-min))
    (let ((case-fold-search t)
          (bound (and (boundp 'url-http-end-of-headers)
                      (markerp url-http-end-of-headers)
                      (marker-position url-http-end-of-headers))))
      (when (re-search-forward (concat "^" (regexp-quote name) ":[ \t]*\\([^\r\n]*\\)") bound t)
        (match-string 1)))))

(defun open-notebook--response-body ()
  "Return the decoded body of the HTTP response in the current buffer."
  (save-excursion
    (if (and (boundp 'url-http-end-of-headers)
             (markerp url-http-end-of-headers)
             (marker-position url-http-end-of-headers))
        (progn
          (goto-char url-http-end-of-headers)
          (when (looking-at "\r?\n") (goto-char (match-end 0))))
      (goto-char (point-min))
      (unless (re-search-forward "\r?\n\r?\n" nil t)
        (goto-char (point-min))))
    (decode-coding-string (buffer-substring-no-properties (point) (point-max)) 'utf-8)))

(defun open-notebook--network-error (server err)
  "Message for a request to SERVER that failed with ERR before any HTTP status."
  (format "could not reach Open Notebook at %s (%s); check `open-notebook-server-url' and that the server is running"
          server
          (if err
              (mapconcat (lambda (x) (format "%s" x)) (if (consp err) (cdr err) (list err)) " ")
            "no response")))

(defun open-notebook--parse-response (status server raw)
  "Parse the response in the current buffer.
STATUS is the `url-retrieve' status plist (or nil), SERVER the server URL.
With RAW return the body text instead of parsed JSON.
Return (ok . VALUE) or (error . MESSAGE)."
  (let ((code (and (boundp 'url-http-response-status) url-http-response-status))
        (err (plist-get status :error)))
    (cond
     ((not (and (integerp code) (> code 0)))
      (cons 'error (open-notebook--network-error server err)))
     ((and (>= code 200) (< code 300))
      (let ((body (open-notebook--response-body)))
        (cond
         (raw (cons 'ok body))
         ((string-empty-p (string-trim body)) (cons 'ok nil))
         (t (condition-case nil
                (cons 'ok (open-notebook--json-parse body))
              (error
               (cons 'error (format "the server at %s did not return JSON; check `open-notebook-server-url'"
                                    server))))))))
     (t
      (cons 'error
            (open-notebook--describe-http-error
             code
             (open-notebook--error-detail (open-notebook--response-body))
             (open-notebook--parse-retry-after (open-notebook--header-value "Retry-After"))))))))

(defun open-notebook--request (method path body callback &optional errback timeout raw)
  "Send an asynchronous METHOD request for PATH with JSON BODY (a plist or nil).
Call CALLBACK with the parsed response (the text when RAW is non-nil) or
ERRBACK with an error message.  Give up after TIMEOUT seconds
\(default `open-notebook-request-timeout')."
  (let* ((server (open-notebook--server))
         (errback (or errback (lambda (msg) (message "Open Notebook: %s" msg))))
         (timeout (or timeout open-notebook-request-timeout))
         (url-request-method method)
         (url-request-extra-headers (open-notebook--headers raw body))
         (url-request-data (and body (open-notebook--json-encode body)))
         (done nil)
         (timer nil)
         (buffer nil))
    (condition-case err
        (setq buffer
              (url-retrieve
               (open-notebook--join-url server path)
               (lambda (status)
                 (let ((response (current-buffer)))
                   (unless done
                     (setq done t)
                     (when timer (cancel-timer timer))
                     (let ((result (open-notebook--parse-response status server raw)))
                       (when (buffer-live-p response) (kill-buffer response))
                       (if (eq (car result) 'ok)
                           (funcall callback (cdr result))
                         (funcall errback (cdr result)))))))
               nil t t))
      (error
       (setq done t)
       (funcall errback (open-notebook--network-error server err))))
    (unless done
      (setq timer
            (run-at-time
             timeout nil
             (lambda ()
               (unless done
                 (setq done t)
                 (when (buffer-live-p buffer)
                   (let ((proc (get-buffer-process buffer)))
                     (when proc (delete-process proc)))
                   (kill-buffer buffer))
                 (funcall errback (format "no answer from %s within %d s" server timeout)))))))
    buffer))

(defun open-notebook--request-sync (method path &optional body timeout raw)
  "Synchronous variant of `open-notebook--request'.
Return the parsed response of METHOD PATH with BODY, or signal a
`user-error'.  TIMEOUT and RAW are as for `open-notebook--request'."
  (let* ((server (open-notebook--server))
         (timeout (or timeout open-notebook-request-timeout))
         (url-request-method method)
         (url-request-extra-headers (open-notebook--headers raw body))
         (url-request-data (and body (open-notebook--json-encode body)))
         (buffer (condition-case err
                     (url-retrieve-synchronously (open-notebook--join-url server path) t t timeout)
                   (error (user-error "Open Notebook: %s" (open-notebook--network-error server err))))))
    (unless buffer
      (user-error "Open Notebook: no answer from %s within %d s" server timeout))
    (unwind-protect
        (let ((result (with-current-buffer buffer
                        (open-notebook--parse-response nil server raw))))
          (if (eq (car result) 'ok)
              (cdr result)
            (user-error "Open Notebook: %s" (cdr result))))
      (kill-buffer buffer))))

;;;; Notebooks

(defun open-notebook--fetch-notebooks ()
  "Return the list of active notebooks, most recently updated first."
  (open-notebook--request-sync "GET" "/api/notebooks?archived=false&order_by=updated%20desc"))

(defun open-notebook--notebook-candidates (notebooks)
  "Return an alist (LABEL . NOTEBOOK) for NOTEBOOKS with unique labels."
  (let ((names (mapcar (lambda (nb) (or (alist-get 'name nb) (alist-get 'id nb))) notebooks)))
    (mapcar (lambda (nb)
              (let ((name (or (alist-get 'name nb) (alist-get 'id nb))))
                (cons (if (> (seq-count (lambda (n) (equal n name)) names) 1)
                          (format "%s <%s>" name (alist-get 'id nb))
                        name)
                      nb)))
            notebooks)))

(defun open-notebook--read-notebook (prompt &optional allow-library default-id)
  "Read a notebook with completion, using PROMPT.
Return the notebook alist.  With ALLOW-LIBRARY offer \"Whole library\"
too, which returns nil.  DEFAULT-ID is the preselected notebook; without
ALLOW-LIBRARY it falls back to the last used and the default notebook."
  (let* ((cands (open-notebook--notebook-candidates (open-notebook--fetch-notebooks)))
         (library "Whole library")
         (default-id (if allow-library
                         default-id
                       (or default-id open-notebook--last-notebook open-notebook-default-notebook)))
         (default (or (car (seq-find (lambda (c) (equal (alist-get 'id (cdr c)) default-id)) cands))
                      (if allow-library library (car (car cands)))))
         (collection (append (and allow-library (list library)) (mapcar #'car cands))))
    (when (and (null cands) (not allow-library))
      (user-error "No notebooks found; create one in Open Notebook first"))
    (let ((choice (completing-read (format-prompt prompt default) collection nil t nil
                                   'open-notebook--notebook-history default)))
      (if (and allow-library (equal choice library))
          nil
        (or (cdr (assoc choice cands))
            (user-error "Unknown notebook: %s" choice))))))

(defun open-notebook--format-time (value)
  "Shorten an ISO timestamp VALUE for display."
  (if (stringp value)
      (replace-regexp-in-string "T" " " (substring value 0 (min 16 (length value))))
    ""))

(defvar-local open-notebook--notebooks nil
  "Notebooks shown in the current notebooks buffer.")

(defun open-notebook--sort-numeric (column)
  "Return a tabulated-list sort predicate comparing COLUMN numerically."
  (lambda (a b)
    (< (string-to-number (aref (cadr a) column))
       (string-to-number (aref (cadr b) column)))))

(defun open-notebook--notebooks-set-entries ()
  "Fill `tabulated-list-entries' from `open-notebook--notebooks'."
  (setq tabulated-list-entries
        (mapcar
         (lambda (nb)
           (let ((id (alist-get 'id nb)))
             (list id
                   (vector (concat (if (equal id open-notebook-default-notebook) "* " "  ")
                                   (or (alist-get 'name nb) id))
                           (format "%s" (or (alist-get 'source_count nb) 0))
                           (format "%s" (or (alist-get 'note_count nb) 0))
                           (open-notebook--format-time (alist-get 'updated nb))))))
         open-notebook--notebooks)))

(defun open-notebook--notebooks-refresh ()
  "Reload notebooks from the server into the current buffer."
  (setq open-notebook--notebooks (open-notebook--fetch-notebooks))
  (open-notebook--notebooks-set-entries))

(defvar open-notebook-notebooks-mode-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "RET") #'open-notebook-notebooks-set-default)
    (define-key map (kbd "o") #'open-notebook-notebooks-browse)
    (define-key map (kbd "a") #'open-notebook-notebooks-ask)
    map)
  "Keymap for `open-notebook-notebooks-mode'.")

(define-derived-mode open-notebook-notebooks-mode tabulated-list-mode "Open-Notebook"
  "Major mode listing Open Notebook notebooks.
\\<open-notebook-notebooks-mode-map>\
\\[open-notebook-notebooks-set-default] sets the default notebook (with a prefix argument it is saved),
\\[open-notebook-notebooks-browse] opens the notebook in the browser,
\\[open-notebook-notebooks-ask] asks a question about it, \\[revert-buffer] reloads."
  (setq tabulated-list-format
        (vector '("Name" 40 t)
                (list "Sources" 8 (open-notebook--sort-numeric 1) :right-align t)
                (list "Notes" 6 (open-notebook--sort-numeric 2) :right-align t)
                '("Updated" 17 t)))
  (setq tabulated-list-padding 1)
  (add-hook 'tabulated-list-revert-hook #'open-notebook--notebooks-refresh nil t)
  (tabulated-list-init-header))

;;;###autoload
(defun open-notebook-list-notebooks ()
  "List Open Notebook notebooks.  RET on a line makes it the default."
  (interactive)
  (let ((buffer (get-buffer-create open-notebook--notebooks-buffer)))
    (with-current-buffer buffer
      (open-notebook-notebooks-mode)
      (open-notebook--notebooks-refresh)
      (tabulated-list-print))
    (pop-to-buffer buffer)))

(defun open-notebook--notebook-at-point ()
  "Return the notebook alist on the current line."
  (let ((id (tabulated-list-get-id)))
    (unless id (user-error "No notebook on this line"))
    (or (seq-find (lambda (nb) (equal (alist-get 'id nb) id)) open-notebook--notebooks)
        (list (cons 'id id) (cons 'name id)))))

(defun open-notebook-notebooks-set-default (&optional save)
  "Make the notebook at point the default.  With SAVE (prefix arg), save it."
  (interactive "P")
  (let* ((nb (open-notebook--notebook-at-point))
         (id (alist-get 'id nb)))
    (if save
        (customize-save-variable 'open-notebook-default-notebook id)
      (setq open-notebook-default-notebook id))
    (setq open-notebook--last-notebook id)
    (open-notebook--notebooks-set-entries)
    (tabulated-list-print t)
    (message "Open Notebook: default notebook is now %s%s"
             (alist-get 'name nb) (if save " (saved)" ""))))

(defun open-notebook-notebooks-browse ()
  "Open the notebook at point in the web app."
  (interactive)
  (browse-url (open-notebook--notebook-url (open-notebook--server)
                                           (alist-get 'id (open-notebook--notebook-at-point)))))

(defun open-notebook-notebooks-ask ()
  "Ask a question about the notebook at point."
  (interactive)
  (let ((nb (open-notebook--notebook-at-point)))
    (open-notebook-ask (open-notebook--read-question) nb)))

;;;; Sending content

(defun open-notebook--capture (notebook payload what)
  "Send PAYLOAD (a plist) to NOTEBOOK as a new source; WHAT describes it."
  (let ((id (alist-get 'id notebook))
        (name (or (alist-get 'name notebook) (alist-get 'id notebook))))
    (setq open-notebook--last-notebook id)
    (message "Open Notebook: sending %s to %s..." what name)
    (open-notebook--request
     "POST" "/api/clients/capture" (append (list :notebook_id id) payload)
     (lambda (res)
       (message "Open Notebook: sent %s to %s (%s); processing continues on the server"
                what name (or (alist-get 'status res) "queued")))
     (lambda (msg) (message "Open Notebook: could not send %s: %s" what msg))
     60)))

(defun open-notebook--send-text (text title)
  "Send TEXT titled TITLE to a notebook chosen with completion."
  (when (string-empty-p (string-trim text))
    (user-error "Nothing to send: the text is empty"))
  (when (> (length text) open-notebook--max-text-chars)
    (user-error "Text is longer than %d characters" open-notebook--max-text-chars))
  (let ((notebook (open-notebook--read-notebook "Send to notebook")))
    (open-notebook--capture notebook (list :text text :title title) (format "%S" title))))

;;;###autoload
(defun open-notebook-send-region (start end &optional title)
  "Send the text between START and END to a notebook as a text source.
Prompt for the TITLE (default: the buffer name) and the notebook."
  (interactive
   (if (use-region-p)
       (list (region-beginning) (region-end))
     (user-error "Select a region first (or use `open-notebook-send-buffer')")))
  (let ((text (buffer-substring-no-properties start end))
        (title (or title (read-string (format-prompt "Title" (buffer-name)) nil nil (buffer-name)))))
    (deactivate-mark)
    (open-notebook--send-text text title)))

;;;###autoload
(defun open-notebook-send-buffer (&optional ask-title)
  "Send the (accessible part of the) buffer to a notebook as a text source.
The title is the buffer name; with prefix argument ASK-TITLE, prompt for it."
  (interactive "P")
  (let ((text (buffer-substring-no-properties (point-min) (point-max)))
        (title (if ask-title
                   (read-string (format-prompt "Title" (buffer-name)) nil nil (buffer-name))
                 (buffer-name))))
    (open-notebook--send-text text title)))

;;;###autoload
(defun open-notebook-send-url (url &optional title)
  "Send the web page at URL to a notebook; TITLE is optional.
Interactively the default is the URL at point."
  (interactive
   (let ((default (thing-at-point 'url t)))
     (list (read-string (format-prompt "URL" default) nil nil default))))
  (let ((url (string-trim (or url ""))))
    (unless (string-match-p "\\`https?://[^ \t\n]+\\'" url)
      (user-error "Not an http(s) URL: %s" url))
    (let ((notebook (open-notebook--read-notebook "Send to notebook")))
      (open-notebook--capture notebook
                              (append (list :url url) (and title (list :title title)))
                              url))))

;;;; Asking

(defun open-notebook--read-question ()
  "Read a question from the minibuffer."
  (let ((q (string-trim (read-string "Ask Open Notebook: " nil 'open-notebook--question-history))))
    (when (string-empty-p q) (user-error "Empty question"))
    (when (> (length q) open-notebook--max-question-chars)
      (user-error "Questions are limited to %d characters" open-notebook--max-question-chars))
    q))

(defun open-notebook--read-scope ()
  "Read the scope of a question: a notebook alist, or nil for the library."
  (let ((nb (open-notebook--read-notebook "Scope" t open-notebook--last-scope)))
    (setq open-notebook--last-scope (alist-get 'id nb))
    nb))

(defun open-notebook--ask-async (question notebook callback errback)
  "Ask QUESTION in NOTEBOOK (nil = library).
CALLBACK gets the response alist and the elapsed seconds; ERRBACK a message."
  (let* ((started (float-time))
         (finished nil)
         (timer nil)
         (stop (lambda ()
                 (setq finished t)
                 (when timer (cancel-timer timer))))
         (body (if notebook
                   (list :question question :notebook_ids (vector (alist-get 'id notebook)))
                 (list :question question))))
    (message "Open Notebook: thinking...")
    (open-notebook--request
     "POST" "/api/clients/ask" body
     (lambda (res)
       (funcall stop)
       (funcall callback res (round (- (float-time) started))))
     (lambda (msg)
       (funcall stop)
       (funcall errback msg))
     open-notebook-ask-timeout)
    (unless finished
      (setq timer (run-at-time 5 5 (lambda ()
                                     (message "Open Notebook: thinking... %d s"
                                              (round (- (float-time) started)))))))))

(define-button-type 'open-notebook-link
  'action #'open-notebook--browse-button
  'follow-link t
  'face 'link)

(defun open-notebook--browse-button (button)
  "Open the URL of BUTTON in the browser."
  (let ((url (button-get button 'open-notebook-url)))
    (if url (browse-url url) (message "Open Notebook: no link for this citation"))))

(defun open-notebook--buttonize-citations (start end)
  "Turn citation text between START and END into buttons."
  (let ((pos start))
    (while (< pos end)
      (let ((next (next-single-property-change pos 'open-notebook-n nil end))
            (url (get-text-property pos 'open-notebook-url)))
        (when (and url (get-text-property pos 'open-notebook-n))
          (make-text-button pos next 'type 'open-notebook-link
                            'open-notebook-url url 'help-echo url))
        (setq pos next)))))

(defvar-local open-notebook--answer-markdown nil
  "The current answer as Markdown with citations.")
(defvar-local open-notebook--answer-question nil)
(defvar-local open-notebook--answer-notebook nil)

(defvar open-notebook-answer-mode-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "TAB") #'forward-button)
    (define-key map (kbd "<backtab>") #'backward-button)
    (define-key map (kbd "w") #'open-notebook-copy-answer)
    (define-key map (kbd "g") #'open-notebook-answer-reask)
    map)
  "Keymap for `open-notebook-answer-mode'.")

(define-derived-mode open-notebook-answer-mode special-mode "Open-Notebook-Answer"
  "Mode for answers from Open Notebook.
\\<open-notebook-answer-mode-map>\
Citations are buttons: RET or a click opens the item in the browser.
\\[open-notebook-copy-answer] copies the answer as Markdown, \\[open-notebook-answer-reask] asks again."
  (setq-local truncate-lines nil)
  (visual-line-mode 1))

(defun open-notebook--insert-header (question notebook)
  "Insert the QUESTION and NOTEBOOK scope header."
  (insert (propertize "Question: " 'face 'bold) question "\n"
          (propertize "Scope: " 'face 'bold)
          (if notebook (or (alist-get 'name notebook) (alist-get 'id notebook)) "Whole library")
          "\n\n"))

(defun open-notebook--prepare-answer-buffer (buffer question notebook)
  "Reset BUFFER for QUESTION in NOTEBOOK and return it."
  (with-current-buffer buffer
    (unless (derived-mode-p 'open-notebook-answer-mode)
      (open-notebook-answer-mode))
    (setq open-notebook--answer-question question
          open-notebook--answer-notebook notebook
          open-notebook--answer-markdown nil)
    (let ((inhibit-read-only t))
      (erase-buffer)
      (open-notebook--insert-header question notebook)))
  buffer)

(defun open-notebook--render-answer (buffer response server seconds)
  "Show RESPONSE from SERVER in BUFFER; SECONDS is the elapsed time."
  (when (buffer-live-p buffer)
    (with-current-buffer buffer
      (let* ((inhibit-read-only t)
             (answer (or (alist-get 'answer response) ""))
             (citations (alist-get 'citations response))
             (conv (open-notebook--convert-markers answer citations server 'button))
             (sources (cdr conv)))
        (erase-buffer)
        (open-notebook--insert-header open-notebook--answer-question open-notebook--answer-notebook)
        (let ((start (point)))
          (insert (string-trim (car conv)))
          (open-notebook--buttonize-citations start (point)))
        (insert "\n")
        (when sources
          (insert "\n" (propertize "Sources" 'face 'bold) "\n")
          (dolist (s sources)
            (insert (format "%3d. " (plist-get s :n)))
            (if (plist-get s :url)
                (insert-text-button (plist-get s :title) 'type 'open-notebook-link
                                    'open-notebook-url (plist-get s :url)
                                    'help-echo (plist-get s :url))
              (insert (plist-get s :title)))
            (when (plist-get s :notebooks)
              (insert (propertize (format " (%s)" (string-join (plist-get s :notebooks) ", "))
                                  'face 'shadow)))
            (insert "\n")))
        (insert "\n" (propertize (format "Answered in %d s. w: copy as Markdown, g: ask again, q: quit."
                                         seconds)
                                 'face 'shadow)
                "\n")
        (setq open-notebook--answer-markdown
              (open-notebook--answer-text answer citations server 'markdown))
        (goto-char (point-min))))))

(defun open-notebook--render-message (buffer text &optional face)
  "Append TEXT with FACE to the answer BUFFER."
  (when (buffer-live-p buffer)
    (with-current-buffer buffer
      (let ((inhibit-read-only t))
        (goto-char (point-max))
        (insert (propertize text 'face (or face 'shadow)) "\n")))))

;;;###autoload
(defun open-notebook-ask (question &optional notebook)
  "Ask Open Notebook QUESTION and show the answer in *Open Notebook*.
NOTEBOOK is a notebook alist, or nil to ask the whole library.
Interactively, prompt for both."
  (interactive (list (open-notebook--read-question) (open-notebook--read-scope)))
  (let* ((server (open-notebook--server))
         (buffer (open-notebook--prepare-answer-buffer
                  (get-buffer-create open-notebook--answer-buffer) question notebook)))
    (open-notebook--render-message buffer "Waiting for the answer (this can take a couple of minutes)...")
    (display-buffer buffer)
    (open-notebook--ask-async
     question notebook
     (lambda (res seconds)
       (open-notebook--render-answer buffer res server seconds)
       (message "Open Notebook: answered in %d s" seconds))
     (lambda (msg)
       (open-notebook--render-message buffer (concat "Error: " msg) 'error)
       (message "Open Notebook: %s" msg)))))

;;;###autoload
(defun open-notebook-ask-and-insert (question &optional notebook)
  "Ask QUESTION in NOTEBOOK (nil = library) and insert the answer at point.
The answer gets numbered citation links and a source list, in Org
syntax in Org buffers and Markdown elsewhere."
  (interactive (progn (barf-if-buffer-read-only)
                      (list (open-notebook--read-question) (open-notebook--read-scope))))
  (let ((server (open-notebook--server))
        (marker (point-marker))
        (style (if (derived-mode-p 'org-mode) 'org 'markdown)))
    (open-notebook--ask-async
     question notebook
     (lambda (res seconds)
       (let ((target (marker-buffer marker)))
         (if (not (buffer-live-p target))
             (message "Open Notebook: the answer arrived but the buffer is gone")
           (condition-case err
               (with-current-buffer target
                 (save-excursion
                   (goto-char marker)
                   (insert (open-notebook--answer-text (alist-get 'answer res)
                                                       (alist-get 'citations res)
                                                       server style)))
                 (message "Open Notebook: inserted the answer into %s (%d s)" (buffer-name) seconds))
             (error (message "Open Notebook: could not insert the answer: %s"
                             (error-message-string err)))))
         (set-marker marker nil)))
     (lambda (msg)
       (set-marker marker nil)
       (message "Open Notebook: %s" msg)))))

(defun open-notebook-copy-answer ()
  "Copy the answer shown in this buffer as Markdown with citations."
  (interactive)
  (unless open-notebook--answer-markdown (user-error "No answer yet"))
  (kill-new open-notebook--answer-markdown)
  (message "Open Notebook: answer copied as Markdown"))

(defun open-notebook-answer-reask ()
  "Ask the question shown in this buffer again."
  (interactive)
  (unless open-notebook--answer-question (user-error "No question in this buffer"))
  (open-notebook-ask open-notebook--answer-question open-notebook--answer-notebook))

;;;###autoload
(defun open-notebook-ping ()
  "Check the connection to the Open Notebook server."
  (interactive)
  (let ((res (open-notebook--request-sync "GET" "/api/clients/ping" nil 15)))
    (message "Open Notebook: connected to %s%s"
             (open-notebook--server)
             (if (alist-get 'api_version res) (format " (API v%s)" (alist-get 'api_version res)) ""))))

;;;; Optional minor mode

(defvar open-notebook-command-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "l") #'open-notebook-list-notebooks)
    (define-key map (kbd "r") #'open-notebook-send-region)
    (define-key map (kbd "b") #'open-notebook-send-buffer)
    (define-key map (kbd "u") #'open-notebook-send-url)
    (define-key map (kbd "a") #'open-notebook-ask)
    (define-key map (kbd "i") #'open-notebook-ask-and-insert)
    (define-key map (kbd "p") #'open-notebook-ping)
    map)
  "Open Notebook commands, bound under C-c n by `open-notebook-mode'.")

(defvar open-notebook-mode-map
  (let ((map (make-sparse-keymap)))
    (define-key map (kbd "C-c n") open-notebook-command-map)
    map)
  "Keymap for `open-notebook-mode'.")

;;;###autoload
(define-minor-mode open-notebook-mode
  "Global minor mode binding Open Notebook commands under C-c n.
\\{open-notebook-command-map}"
  :global t
  :lighter " ON"
  :keymap open-notebook-mode-map
  :group 'open-notebook)

(provide 'open-notebook)
;;; open-notebook.el ends here
