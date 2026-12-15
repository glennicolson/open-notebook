package org.example.opennotebook;

import android.content.Intent;
import android.os.Bundle;
import androidx.activity.EdgeToEdge;
import androidx.core.content.pm.ShortcutInfoCompat;
import androidx.core.content.pm.ShortcutManagerCompat;
import androidx.core.graphics.drawable.IconCompat;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        registerPlugin(SharedConfigPlugin.class);
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);
        publishSettingsShortcut();
    }

    /** Long-press the launcher icon -> "Server settings" opens the shell's settings screen. */
    private void publishSettingsShortcut() {
        try {
            Intent intent = new Intent(SharedConfigPlugin.ACTION_OPEN_SETTINGS, null, this, MainActivity.class);
            ShortcutInfoCompat shortcut = new ShortcutInfoCompat.Builder(this, "server_settings")
                .setShortLabel(getString(R.string.shortcut_settings_short))
                .setLongLabel(getString(R.string.shortcut_settings_long))
                .setIcon(IconCompat.createWithResource(this, R.mipmap.ic_launcher))
                .setIntent(intent)
                .build();
            ShortcutManagerCompat.pushDynamicShortcut(this, shortcut);
        } catch (RuntimeException ignored) {
            // Shortcuts are a convenience; the shell also offers Settings when the server is unreachable.
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        // Also called by BridgeActivity.load() with the launch intent on a cold start.
        if (intent != null && SharedConfigPlugin.ACTION_OPEN_SETTINGS.equals(intent.getAction())) {
            SharedConfigPlugin.setPendingLaunchAction("settings");
            if (bridge != null && bridge.getWebView() != null) {
                bridge.getWebView().loadUrl(bridge.getLocalUrl() + "/#settings");
            }
        }
    }
}
