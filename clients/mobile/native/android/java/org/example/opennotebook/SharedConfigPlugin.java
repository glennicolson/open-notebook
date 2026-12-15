package org.example.opennotebook;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.webkit.WebView;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * Local Capacitor plugin used by the web shell (www/src/settings-store.ts):
 * stores the server URL and access key for ShareActivity, hands over launch
 * actions (the "Server settings" shortcut), and keeps navigation to the
 * configured server inside the WebView while every other link opens in the
 * system browser. Registered in MainActivity.
 */
@CapacitorPlugin(name = "SharedConfig")
public class SharedConfigPlugin extends Plugin {

    static final String ACTION_OPEN_SETTINGS = "org.example.opennotebook.OPEN_SETTINGS";
    private static final List<String> EXTERNAL_SCHEMES = Arrays.asList("http", "https", "mailto", "tel", "sms");

    private static String pendingLaunchAction;

    static synchronized void setPendingLaunchAction(String action) {
        pendingLaunchAction = action;
    }

    private static synchronized String takePendingLaunchAction() {
        String action = pendingLaunchAction;
        pendingLaunchAction = null;
        return action;
    }

    // ------------------------------------------------------------ plugin methods

    @PluginMethod
    public void save(PluginCall call) {
        String serverUrl = call.getString("serverUrl", "");
        String accessKey = call.getString("accessKey", "");
        Uri uri = Uri.parse(serverUrl);
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        if (!(scheme.equals("https") || scheme.equals("http")) || uri.getHost() == null) {
            call.reject("Invalid server URL");
            return;
        }
        whenCalledFromShell(call, () -> {
            SharedConfigStore.save(getContext(), serverUrl, accessKey);
            call.resolve();
        });
    }

    @PluginMethod
    public void load(PluginCall call) {
        whenCalledFromShell(call, () -> {
            JSObject result = new JSObject();
            String url = SharedConfigStore.serverUrl(getContext());
            String key = SharedConfigStore.accessKey(getContext());
            if (url != null) result.put("serverUrl", url);
            if (key != null) result.put("accessKey", key);
            call.resolve(result);
        });
    }

    @PluginMethod
    public void clear(PluginCall call) {
        whenCalledFromShell(call, () -> {
            SharedConfigStore.clear(getContext());
            call.resolve();
        });
    }

    @PluginMethod
    public void consumeLaunchAction(PluginCall call) {
        JSObject result = new JSObject();
        String action = takePendingLaunchAction();
        if (action != null) result.put("action", action);
        call.resolve(result);
    }

    /** Only the bundled shell (served from the local Capacitor origin) may read or change the key. */
    private void whenCalledFromShell(PluginCall call, Runnable body) {
        getActivity().runOnUiThread(() -> {
            WebView webView = getBridge().getWebView();
            String current = webView == null ? null : webView.getUrl();
            if (current == null || !isLocal(Uri.parse(current))) {
                call.reject("Not available on this page");
                return;
            }
            body.run();
        });
    }

    // ------------------------------------------------------------ navigation policy

    private boolean isLocal(Uri url) {
        Uri local = Uri.parse(getBridge().getLocalUrl());
        return same(url.getScheme(), local.getScheme()) && same(url.getHost(), local.getHost()) && url.getPort() == local.getPort();
    }

    private static boolean same(String a, String b) {
        return a != null && a.equalsIgnoreCase(b);
    }

    private static int effectivePort(Uri uri) {
        if (uri.getPort() != -1) return uri.getPort();
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        return scheme.equals("https") ? 443 : scheme.equals("http") ? 80 : -1;
    }

    static boolean sameOrigin(Uri a, Uri b) {
        return same(a.getScheme(), b.getScheme()) && same(a.getHost(), b.getHost()) && effectivePort(a) == effectivePort(b);
    }

    @Override
    public Boolean shouldOverrideLoad(Uri url) {
        String scheme = url.getScheme() == null ? null : url.getScheme().toLowerCase(Locale.ROOT);
        if (scheme == null || isLocal(url)) return null; // the bundled shell: Capacitor decides
        if (scheme.equals("about") || scheme.equals("data") || scheme.equals("blob") || scheme.equals("javascript")) return null;

        String server = SharedConfigStore.serverUrl(getContext());
        if (server != null && sameOrigin(url, Uri.parse(server))) {
            return false; // stay in the WebView
        }

        if (EXTERNAL_SCHEMES.contains(scheme)) {
            try {
                Intent intent = new Intent(Intent.ACTION_VIEW, url);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                getContext().startActivity(intent);
            } catch (ActivityNotFoundException ignored) {
                // nothing can open it: just don't navigate
            }
            return true;
        }
        return null;
    }
}
