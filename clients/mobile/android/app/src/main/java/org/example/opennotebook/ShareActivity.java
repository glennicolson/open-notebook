package org.example.opennotebook;

import android.content.Intent;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Receives ACTION_SEND (text/plain, which is also how Android shares links),
 * lets the user pick a notebook and adds the link or text to it with
 * POST /api/clients/capture. Network calls run on a background thread; the
 * result is shown as a toast.
 */
public class ShareActivity extends AppCompatActivity {

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private AlertDialog dialog;

    private static final class Notebook {
        final String id;
        final String name;
        final int sourceCount;

        Notebook(String id, String name, int sourceCount) {
            this.id = id;
            this.name = name;
            this.sourceCount = sourceCount;
        }
    }

    private static final class ApiException extends Exception {
        ApiException(String message) {
            super(message);
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        Intent intent = getIntent();
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) {
            finish();
            return;
        }

        String server = SharedConfigStore.serverUrl(this);
        if (server == null) {
            toastAndFinish(getString(R.string.share_not_configured));
            return;
        }
        String key = SharedConfigStore.accessKey(this);

        CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        ShareClassifier.Draft draft = ShareClassifier.classify(text == null ? null : text.toString(), subject, null);
        if (draft == null) {
            toastAndFinish(getString(R.string.share_nothing));
            return;
        }

        showProgress(getString(R.string.share_loading_notebooks));
        executor.execute(() -> {
            try {
                List<Notebook> notebooks = fetchNotebooks(server, key);
                runOnUiThread(() -> showPicker(server, key, draft, notebooks));
            } catch (ApiException e) {
                runOnUiThread(() -> toastAndFinish(e.getMessage()));
            }
        });
    }

    @Override
    protected void onDestroy() {
        if (dialog != null) dialog.dismiss();
        executor.shutdownNow();
        super.onDestroy();
    }

    // ------------------------------------------------------------ UI

    private boolean gone() {
        return isFinishing() || isDestroyed();
    }

    private void toastAndFinish(String message) {
        Toast.makeText(getApplicationContext(), message, Toast.LENGTH_LONG).show();
        finish();
    }

    private void showProgress(String message) {
        if (gone()) return;
        if (dialog != null) dialog.dismiss();
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(pad, pad, pad, pad);
        ProgressBar spinner = new ProgressBar(this);
        TextView label = new TextView(this);
        label.setText(message);
        label.setPadding(pad, 0, 0, 0);
        row.addView(spinner);
        row.addView(label);
        dialog = new AlertDialog.Builder(this)
            .setView(row)
            .setCancelable(true)
            .setOnCancelListener(d -> finish())
            .create();
        dialog.show();
    }

    private void showPicker(String server, String key, ShareClassifier.Draft draft, List<Notebook> notebooks) {
        if (gone()) return;
        if (dialog != null) dialog.dismiss();
        if (notebooks.isEmpty()) {
            toastAndFinish(getString(R.string.share_no_notebooks));
            return;
        }
        // The notebook used last time comes first.
        String last = SharedConfigStore.lastNotebookId(this);
        List<Notebook> ordered = new ArrayList<>();
        for (Notebook n : notebooks) if (n.id.equals(last)) ordered.add(n);
        for (Notebook n : notebooks) if (!n.id.equals(last)) ordered.add(n);

        String[] labels = new String[ordered.size()];
        for (int i = 0; i < ordered.size(); i++) {
            Notebook n = ordered.get(i);
            labels[i] = n.sourceCount >= 0 ? n.name + "  (" + n.sourceCount + ")" : n.name;
        }
        String what = draft.isUrl()
            ? getString(R.string.share_title_link, draft.title != null ? draft.title : draft.url)
            : getString(R.string.share_title_text, draft.title != null ? draft.title : shorten(draft.text));

        dialog = new AlertDialog.Builder(this)
            .setTitle(what)
            .setItems(labels, (d, which) -> capture(server, key, draft, ordered.get(which)))
            .setNegativeButton(android.R.string.cancel, (d, which) -> finish())
            .setOnCancelListener(d -> finish())
            .create();
        dialog.show();
    }

    private static String shorten(String text) {
        String oneLine = text.replaceAll("\\s+", " ").trim();
        return oneLine.length() > 60 ? oneLine.substring(0, 59) + "…" : oneLine;
    }

    private void capture(String server, String key, ShareClassifier.Draft draft, Notebook notebook) {
        showProgress(getString(R.string.share_adding, notebook.name));
        executor.execute(() -> {
            String message;
            try {
                JSONObject body = ShareClassifier.captureBody(notebook.id, draft);
                request(server, key, "POST", "/api/clients/capture", body.toString(), 60_000);
                SharedConfigStore.setLastNotebookId(getApplicationContext(), notebook.id);
                message = getString(R.string.share_added, notebook.name);
            } catch (ApiException | IllegalArgumentException e) {
                message = e.getMessage();
            } catch (Exception e) {
                message = getString(R.string.share_failed);
            }
            final String result = message;
            runOnUiThread(() -> toastAndFinish(result));
        });
    }

    // ------------------------------------------------------------ HTTP

    private List<Notebook> fetchNotebooks(String server, String key) throws ApiException {
        String json = request(server, key, "GET", "/api/notebooks?archived=false&order_by=updated%20desc", null, 20_000);
        try {
            JSONArray array = new JSONArray(json);
            List<Notebook> out = new ArrayList<>();
            for (int i = 0; i < array.length(); i++) {
                JSONObject o = array.getJSONObject(i);
                if (o.optBoolean("archived", false)) continue;
                out.add(new Notebook(o.getString("id"), o.optString("name", o.getString("id")), o.optInt("source_count", -1)));
            }
            return out;
        } catch (Exception e) {
            throw new ApiException(getString(R.string.share_bad_response));
        }
    }

    private String request(String server, String key, String method, String path, String body, int timeoutMs)
        throws ApiException {
        HttpURLConnection conn = null;
        try {
            String base = server.endsWith("/") ? server.substring(0, server.length() - 1) : server;
            conn = (HttpURLConnection) new URL(base + path).openConnection();
            conn.setRequestMethod(method);
            conn.setConnectTimeout(15_000);
            conn.setReadTimeout(timeoutMs);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestProperty("Accept", "application/json");
            if (key != null && !key.isEmpty()) conn.setRequestProperty("Authorization", "Bearer " + key);
            if (body != null) {
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                conn.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream out = conn.getOutputStream()) {
                    out.write(bytes);
                }
            }
            int status = conn.getResponseCode();
            String response = readAll(status >= 400 ? conn.getErrorStream() : conn.getInputStream());
            if (status >= 200 && status < 300) return response;
            if (status == 401 || status == 403) throw new ApiException(getString(R.string.share_unauthorized));
            if (status == 429) {
                String retry = conn.getHeaderField("Retry-After");
                throw new ApiException(retry != null
                    ? getString(R.string.share_rate_limited_seconds, retry)
                    : getString(R.string.share_rate_limited));
            }
            String detail = null;
            try {
                detail = new JSONObject(response).optString("detail", null);
            } catch (Exception ignored) {
                // not JSON
            }
            throw new ApiException(detail != null && !detail.isEmpty()
                ? getString(R.string.share_http_error_detail, status, detail)
                : getString(R.string.share_http_error, status));
        } catch (IOException e) {
            throw new ApiException(getString(R.string.share_unreachable));
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private static String readAll(InputStream in) throws IOException {
        if (in == null) return "";
        try (InputStream input = in; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int n;
            while ((n = input.read(buffer)) != -1) out.write(buffer, 0, n);
            return out.toString("UTF-8");
        }
    }
}
