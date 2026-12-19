import SwiftUI

enum Theme {
    static func background(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(red: 0.06, green: 0.09, blue: 0.08) : Color(red: 0.94, green: 0.96, blue: 0.95)
    }

    static func accent(for scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(red: 0.21, green: 0.83, blue: 0.76) : Color(red: 0.02, green: 0.39, blue: 0.33)
    }
}
