;;; open-notebook-test.el --- ERT tests for open-notebook.el  -*- lexical-binding: t; -*-

;;; Commentary:

;; Run from the clients/emacs folder:
;;
;;   emacs -Q --batch -l ert -l open-notebook.el -l test/open-notebook-test.el \
;;         -f ert-run-tests-batch-and-exit
;;
;; Only pure helpers are tested; no network access is needed.

;;; Code:

(require 'ert)
(require 'open-notebook)

(defconst open-notebook-test--server "https://notebook.example.com")

(defconst open-notebook-test--citations
  '(((ref . "source:abc123")
     (kind . "source")
     (id . "source:abc123")
     (title . "Paper [draft]")
     (notebooks ((id . "notebook:abc") (name . "Research")))
     (web_path . "/sources/source%3Aabc123"))
    ((ref . "note:xyz")
     (kind . "note")
     (id . "note:xyz")
     (title . "My note")
     (notebooks ((id . "notebook:abc") (name . "Research")))
     (web_path . "/notebooks/notebook%3Aabc"))))

;;;; URLs

(ert-deftest open-notebook-test-normalize-url ()
  (should (equal (open-notebook--normalize-url "  https://notebook.example.com///  ")
                 "https://notebook.example.com"))
  (should (equal (open-notebook--normalize-url "http://localhost:5055/api/")
                 "http://localhost:5055"))
  (should (equal (open-notebook--normalize-url "localhost:8502") "http://localhost:8502"))
  (should (equal (open-notebook--normalize-url "notebook.example.com")
                 "https://notebook.example.com"))
  (should (equal (open-notebook--normalize-url "http://192.0.2.10:8502/nb/?x=1#y")
                 "http://192.0.2.10:8502/nb"))
  (should (equal (open-notebook--normalize-url "") ""))
  (should (equal (open-notebook--normalize-url nil) "")))

(ert-deftest open-notebook-test-join-url ()
  (should (equal (open-notebook--join-url "https://notebook.example.com/" "/api/clients/ping")
                 "https://notebook.example.com/api/clients/ping"))
  (should (equal (open-notebook--join-url "https://notebook.example.com" "sources/x")
                 "https://notebook.example.com/sources/x"))
  (should (equal (open-notebook--join-url "https://notebook.example.com" "https://other.example.com/a")
                 "https://other.example.com/a"))
  (should (equal (open-notebook--notebook-url "https://notebook.example.com" "notebook:abc")
                 "https://notebook.example.com/notebooks/notebook%3Aabc")))

;;;; Citation markers

(ert-deftest open-notebook-test-markers-to-buttons ()
  (let* ((conv (open-notebook--convert-markers
                "First [note:xyz]. Then [source:abc123] and again [note:xyz]."
                open-notebook-test--citations open-notebook-test--server))
         (text (car conv))
         (sources (cdr conv)))
    (should (equal (substring-no-properties text) "First [1]. Then [2] and again [1]."))
    (should (equal (get-text-property 6 'open-notebook-url text)
                   "https://notebook.example.com/notebooks/notebook%3Aabc"))
    (should (equal (get-text-property 6 'open-notebook-n text) 1))
    (should (equal (get-text-property 16 'open-notebook-url text)
                   "https://notebook.example.com/sources/source%3Aabc123"))
    (should (null (get-text-property 0 'open-notebook-n text)))
    (should (equal (mapcar (lambda (s) (plist-get s :ref)) sources) '("note:xyz" "source:abc123")))
    (should (equal (plist-get (nth 1 sources) :notebooks) '("Research")))))

(ert-deftest open-notebook-test-markers-to-markdown ()
  (should (equal (car (open-notebook--convert-markers
                       "Claim [source:abc123]. Both [source:abc123, note:xyz]."
                       open-notebook-test--citations open-notebook-test--server 'markdown))
                 (concat "Claim [\\[1\\]](https://notebook.example.com/sources/source%3Aabc123). "
                         "Both [\\[1\\]](https://notebook.example.com/sources/source%3Aabc123)"
                         "[\\[2\\]](https://notebook.example.com/notebooks/notebook%3Aabc)."))))

(ert-deftest open-notebook-test-markers-to-org ()
  (should (equal (car (open-notebook--convert-markers
                       "Claim [source:abc123]."
                       open-notebook-test--citations open-notebook-test--server 'org))
                 "Claim [[[https://notebook.example.com/sources/source%3Aabc123][1]]].")))

(ert-deftest open-notebook-test-unknown-and-untouched-markers ()
  (let ((conv (open-notebook--convert-markers "A [source:zzz] B [note:nope]" nil
                                              open-notebook-test--server 'markdown)))
    (should (equal (car conv)
                   "A [\\[1\\]](https://notebook.example.com/sources/source%3Azzz) B \\[2\\]"))
    (should (null (plist-get (nth 1 (cdr conv)) :url))))
  (let ((text "See [source:abc123](https://x.example.com) and [TODO] and [http://x]"))
    (should (equal (car (open-notebook--convert-markers text open-notebook-test--citations
                                                        open-notebook-test--server 'markdown))
                   text))))

(ert-deftest open-notebook-test-uncited-citations-are-listed ()
  (let ((sources (cdr (open-notebook--convert-markers "No markers." open-notebook-test--citations
                                                      open-notebook-test--server))))
    (should (equal (mapcar (lambda (s) (plist-get s :n)) sources) '(1 2)))))

(ert-deftest open-notebook-test-answer-text ()
  (should (equal (open-notebook--answer-text "Claim [source:abc123]." open-notebook-test--citations
                                             open-notebook-test--server 'markdown)
                 (concat "Claim [\\[1\\]](https://notebook.example.com/sources/source%3Aabc123).\n"
                         "\n**Sources**\n\n"
                         "1. [Paper \\[draft\\]](https://notebook.example.com/sources/source%3Aabc123) (Research)\n"
                         "2. [My note](https://notebook.example.com/notebooks/notebook%3Aabc) (Research)\n")))
  (should (string-match-p
           (regexp-quote "1. [[https://notebook.example.com/sources/source%3Aabc123][Paper (draft)]] (Research)")
           (open-notebook--answer-text "Claim [source:abc123]." open-notebook-test--citations
                                       open-notebook-test--server 'org))))

;;;; Errors and JSON

(ert-deftest open-notebook-test-error-messages ()
  (should (string-match-p "access key" (open-notebook--describe-http-error 401 "")))
  (should (string-match-p "30 s" (open-notebook--describe-http-error 429 "" 30)))
  (should (equal (open-notebook--parse-retry-after "12") 12))
  (should (null (open-notebook--parse-retry-after "soon")))
  (should (equal (open-notebook--error-detail "{\"detail\": \"Notebook not found\"}")
                 "Notebook not found"))
  (should (equal (open-notebook--error-detail
                  "{\"detail\": [{\"msg\": \"field required\"}, {\"msg\": \"too long\"}]}")
                 "field required; too long"))
  (should (equal (open-notebook--error-detail "<!DOCTYPE html><html></html>")
                 "the server returned an HTML page")))

(ert-deftest open-notebook-test-json-round-trip ()
  (let* ((bytes (open-notebook--json-encode
                 (list :question "Ünïcode?" :notebook_ids (vector "notebook:abc"))))
         (parsed (open-notebook--json-parse (decode-coding-string bytes 'utf-8))))
    (should-not (multibyte-string-p bytes))
    (should (equal (alist-get 'question parsed) "Ünïcode?"))
    (should (equal (alist-get 'notebook_ids parsed) '("notebook:abc")))))

(ert-deftest open-notebook-test-notebook-candidates ()
  (let ((cands (open-notebook--notebook-candidates
                '(((id . "notebook:a") (name . "Research"))
                  ((id . "notebook:b") (name . "Research"))
                  ((id . "notebook:c") (name . "Ideas"))))))
    (should (equal (mapcar #'car cands)
                   '("Research <notebook:a>" "Research <notebook:b>" "Ideas")))))

(provide 'open-notebook-test)
;;; open-notebook-test.el ends here
