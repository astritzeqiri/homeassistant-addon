import UIKit
import UserNotifications

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        // iOS also launches the app without a window, for example after a remote start, to hand over a token.
        RemoteActivities.shared.start()
        return true
    }

    nonisolated func application(_ application: UIApplication,
                                 didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        let token = LiveActivityWire.hex(deviceToken)
        Task { @MainActor in
            await RemoteActivities.shared.setNotificationToken(token)
        }
    }

    nonisolated func application(_ application: UIApplication,
                                 didFailToRegisterForRemoteNotificationsWithError error: Error) {
        Task { @MainActor in
            await RemoteActivities.shared.setNotificationToken(nil)
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .sound, .list]
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            didReceive response: UNNotificationResponse) async {
        let info = response.notification.request.content.userInfo
        let installation = info["installation"] as? String
        let link = info["url"] as? String
        if let action = RichNotification.action(in: response.actionIdentifier) {
            await RemoteActivities.shared.pressNotification(
                installation: installation, notificationID: info["notification_id"] as? String, action: action)
            return
        }
        guard response.actionIdentifier == UNNotificationDefaultActionIdentifier else { return }
        await RemoteActivities.shared.openNotification(installation: installation, link: link)
    }
}
