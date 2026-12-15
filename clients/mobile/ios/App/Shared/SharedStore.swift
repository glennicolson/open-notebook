import Foundation
import Security

/// Server URL and access key shared between the app and the share extension.
///
/// - The server URL lives in the App Group's UserDefaults.
/// - The access key lives in the Keychain, in the App Group's access group, so
///   only this app and its extension can read it.
///
/// The App Group id comes from the `OpenNotebookAppGroup` Info.plist key (both
/// targets) and must match the `com.apple.security.application-groups`
/// entitlement of both targets.
enum SharedStore {
    static let fallbackAppGroup = "group.org.example.opennotebook"

    static var appGroup: String {
        (Bundle.main.object(forInfoDictionaryKey: "OpenNotebookAppGroup") as? String)
            .flatMap { $0.isEmpty ? nil : $0 } ?? fallbackAppGroup
    }

    private static let serverURLKey = "serverUrl"
    private static let lastNotebookKey = "lastNotebookId"
    private static let keychainService = "OpenNotebookAccessKey"
    private static let keychainAccount = "default"

    static var defaults: UserDefaults {
        UserDefaults(suiteName: appGroup) ?? .standard
    }

    // MARK: Server URL

    static func serverURL() -> String? {
        let value = defaults.string(forKey: serverURLKey)
        return (value?.isEmpty ?? true) ? nil : value
    }

    static func setServerURL(_ url: String?) {
        if let url = url, !url.isEmpty {
            defaults.set(url, forKey: serverURLKey)
        } else {
            defaults.removeObject(forKey: serverURLKey)
        }
    }

    // MARK: Last notebook used by the share extension

    static var lastNotebookId: String? {
        get { defaults.string(forKey: lastNotebookKey) }
        set { defaults.set(newValue, forKey: lastNotebookKey) }
    }

    // MARK: Access key (Keychain)

    private static func baseQuery(withGroup: Bool) -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount,
        ]
        if withGroup {
            query[kSecAttrAccessGroup as String] = appGroup
        }
        return query
    }

    static func accessKey() -> String? {
        for withGroup in [true, false] {
            var query = baseQuery(withGroup: withGroup)
            query[kSecReturnData as String] = true
            query[kSecMatchLimit as String] = kSecMatchLimitOne
            var item: CFTypeRef?
            if SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
               let data = item as? Data,
               let key = String(data: data, encoding: .utf8), !key.isEmpty {
                return key
            }
        }
        return nil
    }

    /// Stores the key. Returns false if the Keychain refused it.
    @discardableResult
    static func setAccessKey(_ key: String?) -> Bool {
        deleteAccessKey()
        guard let key = key, !key.isEmpty, let data = key.data(using: .utf8) else { return true }
        for withGroup in [true, false] {
            // Without the App Group entitlement (e.g. an unsigned simulator build)
            // the shared access group is refused; fall back to an app-private item
            // so the app itself still works. The share extension then cannot see it.
            var query = baseQuery(withGroup: withGroup)
            query[kSecValueData as String] = data
            query[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
            if SecItemAdd(query as CFDictionary, nil) == errSecSuccess {
                return true
            }
        }
        return false
    }

    static func deleteAccessKey() {
        SecItemDelete(baseQuery(withGroup: true) as CFDictionary)
        SecItemDelete(baseQuery(withGroup: false) as CFDictionary)
    }

    static func clear() {
        setServerURL(nil)
        deleteAccessKey()
        defaults.removeObject(forKey: lastNotebookKey)
    }
}
