import Foundation

/// What a share becomes in Open Notebook. Mirrors www/src/share.ts (the
/// reference implementation covered by the unit tests): keep them in step.
enum CaptureDraft {
    case url(String, title: String?)
    case text(String, title: String?, pageURL: String?)
}

enum ShareClassifier {
    static let maxTextChars = 2_000_000
    static let maxTitleChars = 300
    static let maxTitleAroundURL = 280

    private static let urlRegex = try! NSRegularExpression(pattern: #"https?://[^\s<>"'`]+"#, options: [.caseInsensitive])
    private static let trailingPunct = CharacterSet(charactersIn: ".,;:!?)]}>'\"»”’")
    private static let titleTrim = CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: "-–—|:•·.,;"))

    /// The string if it is exactly one absolute http(s) URL.
    static func asHTTPURL(_ value: String?) -> String? {
        guard let v = value?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty,
              v.rangeOfCharacter(from: .whitespacesAndNewlines) == nil,
              let url = URL(string: v), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https", let host = url.host, !host.isEmpty else { return nil }
        return v
    }

    static func findURLs(_ text: String) -> [String] {
        let ns = text as NSString
        return urlRegex.matches(in: text, range: NSRange(location: 0, length: ns.length)).compactMap { match in
            var s = ns.substring(with: match.range)
            while let last = s.unicodeScalars.last, trailingPunct.contains(last) { s.removeLast() }
            return asHTTPURL(s)
        }
    }

    static func cleanTitle(_ value: String?) -> String? {
        guard let value = value else { return nil }
        let collapsed = value.components(separatedBy: .whitespacesAndNewlines).filter { !$0.isEmpty }.joined(separator: " ")
        let t = collapsed.trimmingCharacters(in: titleTrim)
        if t.isEmpty { return nil }
        return t.count > maxTitleChars ? String(t.prefix(maxTitleChars - 1)) + "…" : t
    }

    static func classify(text rawText: String?, subject: String?, url explicit: String?) -> CaptureDraft? {
        let text = (rawText ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let subjectTitle = cleanTitle(subject)
        let explicitURL = asHTTPURL(explicit)

        if let u = asHTTPURL(text) { return .url(u, title: subjectTitle) }

        if let u = explicitURL, text.isEmpty || text.count <= maxTitleAroundURL {
            return .url(u, title: cleanTitle(text) ?? subjectTitle)
        }

        if !text.isEmpty {
            let urls = findURLs(text)
            if explicitURL == nil, urls.count == 1 {
                let rest = text.components(separatedBy: urls[0]).joined(separator: " ")
                let lines = rest.split(whereSeparator: \.isNewline).filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
                if rest.trimmingCharacters(in: .whitespacesAndNewlines).count <= maxTitleAroundURL, lines.count <= 2 {
                    return .url(urls[0], title: cleanTitle(rest) ?? subjectTitle)
                }
            }
            return .text(text, title: subjectTitle, pageURL: explicitURL)
        }

        if let u = explicitURL { return .url(u, title: subjectTitle) }
        return nil
    }

    /// JSON body for POST /api/clients/capture.
    static func captureBody(notebookId: String, draft: CaptureDraft) throws -> [String: Any] {
        var body: [String: Any] = ["notebook_id": notebookId]
        switch draft {
        case let .url(url, title):
            body["url"] = url
            if let title = title { body["title"] = title }
        case let .text(text, title, pageURL):
            if text.unicodeScalars.count > maxTextChars {
                throw ClientError.message("The text is too long (the limit is 2,000,000 characters).")
            }
            body["text"] = text
            if let title = title { body["title"] = title }
            if let pageURL = pageURL { body["page_url"] = pageURL }
        }
        return body
    }
}
