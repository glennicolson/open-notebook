package org.example.opennotebook;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Decides whether a share is a link or text, and builds the capture body.
 * Mirrors www/src/share.ts (the reference implementation covered by the unit
 * tests): keep them in step.
 */
final class ShareClassifier {
    static final int MAX_TEXT_CHARS = 2_000_000;
    static final int MAX_TITLE_CHARS = 300;
    static final int MAX_TITLE_AROUND_URL = 280;

    private static final Pattern URL_PATTERN = Pattern.compile("https?://[^\\s<>\"'`]+", Pattern.CASE_INSENSITIVE);
    private static final String TRAILING_PUNCT = ".,;:!?)]}>'\"»”’";
    private static final Pattern TITLE_EDGES = Pattern.compile("^[\\s\\-–—|:•·.,;]+|[\\s\\-–—|:•·.,;]+$");

    /** A capture: either url != null (link) or text != null (text). */
    static final class Draft {
        final String url;
        final String text;
        final String title;
        final String pageUrl;

        Draft(String url, String text, String title, String pageUrl) {
            this.url = url;
            this.text = text;
            this.title = title;
            this.pageUrl = pageUrl;
        }

        boolean isUrl() {
            return url != null;
        }
    }

    private ShareClassifier() {}

    static String asHttpUrl(String value) {
        if (value == null) return null;
        String v = value.trim();
        if (v.isEmpty() || v.matches("(?s).*\\s.*")) return null;
        try {
            URI uri = new URI(v);
            String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
            if ((scheme.equals("http") || scheme.equals("https")) && uri.getHost() != null && !uri.getHost().isEmpty()) {
                return v;
            }
        } catch (Exception ignored) {
            // java.net.URI is stricter than browsers (e.g. unescaped "|" or non-ASCII
            // characters in the path); accept those when the scheme and host look right.
            if (v.matches("(?i)^https?://[^\\s/?#@]+([/?#].*)?$")) return v;
        }
        return null;
    }

    static List<String> findUrls(String text) {
        List<String> out = new ArrayList<>();
        Matcher m = URL_PATTERN.matcher(text);
        while (m.find()) {
            String s = m.group();
            while (!s.isEmpty() && TRAILING_PUNCT.indexOf(s.charAt(s.length() - 1)) >= 0) {
                s = s.substring(0, s.length() - 1);
            }
            String url = asHttpUrl(s);
            if (url != null) out.add(url);
        }
        return out;
    }

    static String cleanTitle(String value) {
        if (value == null) return null;
        String t = TITLE_EDGES.matcher(value.replaceAll("\\s+", " ")).replaceAll("").trim();
        if (t.isEmpty()) return null;
        return t.length() > MAX_TITLE_CHARS ? t.substring(0, MAX_TITLE_CHARS - 1) + "…" : t;
    }

    static Draft classify(String rawText, String subject, String explicit) {
        String text = rawText == null ? "" : rawText.trim();
        String subjectTitle = cleanTitle(subject);
        String explicitUrl = asHttpUrl(explicit);

        String textUrl = asHttpUrl(text);
        if (textUrl != null) return new Draft(textUrl, null, subjectTitle, null);

        if (explicitUrl != null && (text.isEmpty() || text.length() <= MAX_TITLE_AROUND_URL)) {
            String caption = cleanTitle(text);
            return new Draft(explicitUrl, null, caption != null ? caption : subjectTitle, null);
        }

        if (!text.isEmpty()) {
            List<String> urls = findUrls(text);
            if (explicitUrl == null && urls.size() == 1) {
                String rest = text.replace(urls.get(0), " ");
                int lines = 0;
                for (String line : rest.split("\n")) if (!line.trim().isEmpty()) lines++;
                if (rest.trim().length() <= MAX_TITLE_AROUND_URL && lines <= 2) {
                    String caption = cleanTitle(rest);
                    return new Draft(urls.get(0), null, caption != null ? caption : subjectTitle, null);
                }
            }
            return new Draft(null, text, subjectTitle, explicitUrl);
        }

        if (explicitUrl != null) return new Draft(explicitUrl, null, subjectTitle, null);
        return null;
    }

    /** JSON body for POST /api/clients/capture. */
    static JSONObject captureBody(String notebookId, Draft draft) throws JSONException {
        JSONObject body = new JSONObject();
        body.put("notebook_id", notebookId);
        if (draft.isUrl()) {
            body.put("url", draft.url);
        } else {
            if (draft.text.codePointCount(0, draft.text.length()) > MAX_TEXT_CHARS) {
                throw new IllegalArgumentException("The text is too long (the limit is 2,000,000 characters).");
            }
            body.put("text", draft.text);
            if (draft.pageUrl != null) body.put("page_url", draft.pageUrl);
        }
        if (draft.title != null) body.put("title", draft.title);
        return body;
    }
}
