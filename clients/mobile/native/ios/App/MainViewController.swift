import UIKit
import Capacitor

/// The Capacitor bridge view controller, with the app's local plugin
/// registered and a way to jump back to the settings screen of the shell.
class MainViewController: CAPBridgeViewController {
    /// The live instance, so quick actions can reach the WebView.
    static weak var current: MainViewController?

    override func capacitorDidLoad() {
        super.capacitorDidLoad()
        MainViewController.current = self
        bridge?.registerPluginInstance(SharedConfigPlugin())
    }

    /// Load the bundled shell's settings screen (index.html#settings).
    func showSettings() {
        guard let bridge = bridge, let webView = webView else { return }
        var components = URLComponents(url: bridge.config.localURL, resolvingAgainstBaseURL: false)
        components?.path = "/"
        components?.fragment = "settings"
        if let url = components?.url {
            webView.load(URLRequest(url: url))
        }
    }
}

/// Home-screen quick actions (Info.plist UIApplicationShortcutItems).
enum QuickActions {
    static let settingsSuffix = ".settings"

    @discardableResult
    static func handle(_ item: UIApplicationShortcutItem) -> Bool {
        guard item.type.hasSuffix(settingsSuffix) else { return false }
        SharedConfigPlugin.pendingLaunchAction = "settings"
        // When the app is already running, switch to the settings screen now;
        // on a cold start the shell picks the pending action up itself.
        MainViewController.current?.showSettings()
        return true
    }
}
