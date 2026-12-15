import Foundation
import Capacitor
import UIKit
import WebKit

/// Local Capacitor plugin used by the web shell (www/src/settings-store.ts):
///  - writes the server URL and access key to the store shared with the share
///    extension (App Group UserDefaults + Keychain);
///  - hands over launch actions (the "Server settings" home-screen shortcut);
///  - decides where top-level navigations go: the configured server stays in the
///    app's WebView, every other http(s)/mailto/tel link opens in the system.
///
/// Registered in MainViewController.capacitorDidLoad().
@objc(SharedConfigPlugin)
public class SharedConfigPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "SharedConfigPlugin"
    public let jsName = "SharedConfig"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "save", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "load", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "clear", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "consumeLaunchAction", returnType: CAPPluginReturnPromise),
    ]

    /// Set by the scene delegate when the app is opened from a quick action.
    static var pendingLaunchAction: String?

    // MARK: Plugin methods (only callable from the bundled shell)

    @objc func save(_ call: CAPPluginCall) {
        let serverUrl = call.getString("serverUrl") ?? ""
        let accessKey = call.getString("accessKey") ?? ""
        guard let url = URL(string: serverUrl), let scheme = url.scheme?.lowercased(),
              scheme == "https" || scheme == "http", url.host != nil else {
            call.reject("Invalid server URL")
            return
        }
        whenCalledFromShell(call) {
            SharedStore.setServerURL(serverUrl)
            if SharedStore.setAccessKey(accessKey) {
                call.resolve()
            } else {
                call.reject("Could not store the access key in the Keychain")
            }
        }
    }

    @objc func load(_ call: CAPPluginCall) {
        whenCalledFromShell(call) {
            var result: [String: Any] = [:]
            if let url = SharedStore.serverURL() { result["serverUrl"] = url }
            if let key = SharedStore.accessKey() { result["accessKey"] = key }
            call.resolve(result)
        }
    }

    @objc func clear(_ call: CAPPluginCall) {
        whenCalledFromShell(call) {
            SharedStore.clear()
            call.resolve()
        }
    }

    @objc func consumeLaunchAction(_ call: CAPPluginCall) {
        DispatchQueue.main.async {
            let action = SharedConfigPlugin.pendingLaunchAction
            SharedConfigPlugin.pendingLaunchAction = nil
            call.resolve(action.map { ["action": $0] } ?? [:])
        }
    }

    /// iOS injects the Capacitor bridge into every page, including the remote
    /// web app. Only the bundled shell may read or change the stored key.
    private func whenCalledFromShell(_ call: CAPPluginCall, _ body: @escaping () -> Void) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self, let bridge = self.bridge, let current = bridge.webView?.url else {
                call.reject("Not available")
                return
            }
            let local = bridge.config.localURL
            guard current.scheme == local.scheme, current.host == local.host else {
                call.reject("Not available on this page")
                return
            }
            body()
        }
    }

    // MARK: Navigation policy

    private static func origin(of url: URL) -> (String, String, Int)? {
        guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased() else { return nil }
        let port = url.port ?? (scheme == "https" ? 443 : scheme == "http" ? 80 : -1)
        return (scheme, host, port)
    }

    override public func shouldOverrideLoad(_ navigationAction: WKNavigationAction) -> NSNumber? {
        guard let url = navigationAction.request.url, let scheme = url.scheme?.lowercased() else { return nil }

        // Sub-frames (iframes) follow Capacitor's defaults.
        let isNewWindow = navigationAction.targetFrame == nil
        guard isNewWindow || navigationAction.targetFrame?.isMainFrame == true else { return nil }

        // The bundled shell and internal schemes: Capacitor decides.
        if let bridge = bridge {
            let local = bridge.config.localURL
            if url.scheme == local.scheme && url.host == local.host { return nil }
        }
        if ["about", "data", "blob"].contains(scheme) { return nil }

        if let server = SharedStore.serverURL().flatMap(URL.init(string:)),
           let serverOrigin = SharedConfigPlugin.origin(of: server),
           let target = SharedConfigPlugin.origin(of: url),
           serverOrigin == target {
            if isNewWindow {
                // target=_blank to our own server: keep it inside the app.
                let request = navigationAction.request
                DispatchQueue.main.async { [weak self] in
                    _ = self?.bridge?.webView?.load(request)
                }
                return true
            }
            return false // allow
        }

        // Anything else goes to the system (Safari, Mail, Phone...).
        if ["http", "https", "mailto", "tel", "sms"].contains(scheme) {
            DispatchQueue.main.async {
                UIApplication.shared.open(url, options: [:], completionHandler: nil)
            }
            return true
        }
        return nil
    }
}
