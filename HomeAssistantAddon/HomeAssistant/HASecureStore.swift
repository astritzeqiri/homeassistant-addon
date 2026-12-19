import Foundation
import Security

struct HAStoredProfile: Codable, Sendable {
    var profile: HAProfile
    let userID: String
    var refreshTokens: [UUID: String]
}

struct HASecureStore: Sendable {
    var load: @Sendable () throws -> [HAStoredProfile]
    var save: @Sendable ([HAStoredProfile]) throws -> Void

    static var keychain: Self {
        Self(load: {
            var query = keychainQuery
            query[kSecReturnData as String] = true
            query[kSecMatchLimit as String] = kSecMatchLimitOne
            var result: CFTypeRef?
            let status = SecItemCopyMatching(query as CFDictionary, &result)
            if status == errSecItemNotFound { return [] }
            guard status == errSecSuccess, let bytes = result as? Data,
                  let saved = try? JSONDecoder().decode([HAStoredProfile].self, from: bytes) else { throw HAError.lockedStorage }
            return saved
        }, save: { records in
            let query = keychainQuery
            if records.isEmpty {
                let status = SecItemDelete(query as CFDictionary)
                guard status == errSecSuccess || status == errSecItemNotFound else { throw HAError.lockedStorage }
                return
            }
            let bytes = try JSONEncoder().encode(records)
            let status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: bytes] as CFDictionary)
            if status == errSecItemNotFound {
                var attributes = query
                attributes[kSecValueData as String] = bytes
                attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
                guard SecItemAdd(attributes as CFDictionary, nil) == errSecSuccess else { throw HAError.lockedStorage }
            } else if status != errSecSuccess {
                throw HAError.lockedStorage
            }
        })
    }

    private static var keychainQuery: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "\(Bundle.main.bundleIdentifier ?? "HomeAssistantAddon").homeassistant",
         kSecAttrAccount as String: "server-profiles-v1",
         kSecAttrSynchronizable as String: false]
    }
}
