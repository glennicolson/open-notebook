#!/usr/bin/env node
// Copy the Open Notebook native code from native/ into the Capacitor projects
// and patch the generated project files. Safe to run any number of times.
//
//   native/ios/App/*            -> ios/App/App/            (plugin, view controller, scene delegate, entitlements)
//   native/ios/Shared/*         -> ios/App/Shared/          (compiled into app + extension)
//   native/ios/ShareExtension/* -> ios/App/ShareExtension/
//   native/android/java/...     -> android/app/src/main/java/...
//   native/android/res/...      -> android/app/src/main/res/...
//
// Then: Info.plist keys (App Group id, quick action, local-network ATS),
// the Xcode project (scripts/add-ios-share-extension.mjs) and AndroidManifest.xml
// (ShareActivity, network security config).

import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const native = join(root, 'native');
const APP_GROUP = 'group.org.example.opennotebook';

function copyDir(from, to) {
  cpSync(from, to, { recursive: true, force: true });
  console.log(`  copied ${from.replace(`${root}/`, '')} -> ${to.replace(`${root}/`, '')}`);
}

// ------------------------------------------------------------------ iOS
const iosApp = join(root, 'ios', 'App');
if (existsSync(iosApp)) {
  console.log('iOS:');
  copyDir(join(native, 'ios', 'App'), join(iosApp, 'App'));
  copyDir(join(native, 'ios', 'Shared'), join(iosApp, 'Shared'));
  copyDir(join(native, 'ios', 'ShareExtension'), join(iosApp, 'ShareExtension'));

  const plist = join(iosApp, 'App', 'Info.plist');
  const set = (key, json) => execFileSync('plutil', ['-replace', key, '-json', JSON.stringify(json), plist]);
  try {
    set('OpenNotebookAppGroup', APP_GROUP);
    set('NSAppTransportSecurity', { NSAllowsLocalNetworking: true });
    set('UIApplicationShortcutItems', [
      {
        UIApplicationShortcutItemType: '$(PRODUCT_BUNDLE_IDENTIFIER).settings',
        UIApplicationShortcutItemTitle: 'Server settings',
        UIApplicationShortcutItemIconSymbolName: 'gearshape',
      },
    ]);
    // plutil rewrites the file as XML; keep it that way (it already was).
    execFileSync('plutil', ['-convert', 'xml1', plist]);
    console.log('  patched ios/App/App/Info.plist');
  } catch (err) {
    console.warn(`  could not patch Info.plist with plutil (${err.message}); add the keys by hand (see README).`);
  }

  execFileSync(process.execPath, [join(root, 'scripts', 'add-ios-share-extension.mjs')], { stdio: 'inherit' });
} else {
  console.log('iOS: no ios/ folder (run "npx cap add ios"), skipped.');
}

// ------------------------------------------------------------------ Android
const androidMain = join(root, 'android', 'app', 'src', 'main');
if (existsSync(androidMain)) {
  console.log('Android:');
  copyDir(join(native, 'android', 'java'), join(androidMain, 'java'));
  copyDir(join(native, 'android', 'res'), join(androidMain, 'res'));

  const manifestPath = join(androidMain, 'AndroidManifest.xml');
  let manifest = readFileSync(manifestPath, 'utf8');
  const original = manifest;

  if (!manifest.includes('android:networkSecurityConfig')) {
    manifest = manifest.replace(
      /<application\b/,
      '<application\n        android:networkSecurityConfig="@xml/network_security_config"',
    );
  }

  if (!manifest.includes('.ShareActivity')) {
    const shareActivity = `
        <!-- Open Notebook share sheet target: links and text (Android shares links as text/plain). -->
        <activity
            android:name=".ShareActivity"
            android:exported="true"
            android:excludeFromRecents="true"
            android:taskAffinity=""
            android:label="@string/share_label"
            android:theme="@style/OpenNotebookShareTheme">
            <intent-filter>
                <action android:name="android.intent.action.SEND" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="text/plain" />
            </intent-filter>
        </activity>
`;
    manifest = manifest.replace(/(\n\s*)<\/application>/, `${shareActivity}$1</application>`);
  }

  if (manifest !== original) {
    writeFileSync(manifestPath, manifest);
    console.log('  patched android/app/src/main/AndroidManifest.xml');
  } else {
    console.log('  AndroidManifest.xml already patched');
  }
} else {
  console.log('Android: no android/ folder (run "npx cap add android"), skipped.');
}
