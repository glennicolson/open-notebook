package org.example.opennotebook;

import android.content.Context;
import android.content.SharedPreferences;

/**
 * Server URL and access key, written by the app (SharedConfigPlugin) and read
 * by ShareActivity. Stored in the app's private SharedPreferences, which no
 * other app can read.
 */
final class SharedConfigStore {
    private static final String FILE = "open_notebook_shared";
    private static final String KEY_SERVER_URL = "serverUrl";
    private static final String KEY_ACCESS_KEY = "accessKey";
    private static final String KEY_LAST_NOTEBOOK = "lastNotebookId";

    private SharedConfigStore() {}

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(FILE, Context.MODE_PRIVATE);
    }

    static String serverUrl(Context context) {
        String value = prefs(context).getString(KEY_SERVER_URL, null);
        return value == null || value.isEmpty() ? null : value;
    }

    static String accessKey(Context context) {
        String value = prefs(context).getString(KEY_ACCESS_KEY, null);
        return value == null || value.isEmpty() ? null : value;
    }

    static String lastNotebookId(Context context) {
        return prefs(context).getString(KEY_LAST_NOTEBOOK, null);
    }

    static void setLastNotebookId(Context context, String id) {
        prefs(context).edit().putString(KEY_LAST_NOTEBOOK, id).apply();
    }

    static void save(Context context, String serverUrl, String accessKey) {
        SharedPreferences.Editor editor = prefs(context).edit().putString(KEY_SERVER_URL, serverUrl);
        if (accessKey == null || accessKey.isEmpty()) {
            editor.remove(KEY_ACCESS_KEY);
        } else {
            editor.putString(KEY_ACCESS_KEY, accessKey);
        }
        editor.commit();
    }

    static void clear(Context context) {
        prefs(context).edit().clear().commit();
    }
}
