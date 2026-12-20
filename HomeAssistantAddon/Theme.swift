import SwiftUI
import UIKit

/// The app's colours. Each one resolves for light and dark mode on its own, so views need no colour scheme.
enum Theme {
    /// Screen background: a faint green tint behind every list, form and page.
    static let background = dynamic(light: (0.94, 0.96, 0.95), dark: (0.06, 0.09, 0.08))
    /// Grouped rows on that background.
    static let row = dynamic(light: (1, 1, 1), dark: (0.10, 0.14, 0.13))
    /// Teal for tint, links and filled buttons. Matches the AccentColor asset.
    static let accent = dynamic(light: (0.02, 0.39, 0.33), dark: (0.21, 0.83, 0.76))
    /// Label colour on an `accent` fill: white on the deep light-mode teal, near-black on the bright dark-mode teal.
    static let onAccent = dynamic(light: (1, 1, 1), dark: (0.02, 0.12, 0.10))

    private static func dynamic(light: (Double, Double, Double), dark: (Double, Double, Double)) -> Color {
        Color(uiColor: UIColor { traits in
            let value = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: value.0, green: value.1, blue: value.2, alpha: 1)
        })
    }
}

extension View {
    /// A list or form on the app's tinted background, with rows to match.
    func themedList() -> some View {
        scrollContentBackground(.hidden)
            .background(Theme.background.ignoresSafeArea())
    }

    /// A filled teal button whose label stays readable in both modes.
    func prominentButton() -> some View {
        buttonStyle(.borderedProminent)
            .tint(Theme.accent)
    }
}

/// A button label that reads on an `accent` fill. `.borderedProminent` would draw it white,
/// which is unreadable on the bright dark-mode teal.
struct ProminentLabel: View {
    let title: String
    let systemImage: String?
    var fill = false

    init(_ title: String, systemImage: String? = nil, fill: Bool = false) {
        self.title = title
        self.systemImage = systemImage
        self.fill = fill
    }

    var body: some View {
        Group {
            if let systemImage { Label(title, systemImage: systemImage) } else { Text(title) }
        }
        .foregroundStyle(Theme.onAccent)
        .frame(maxWidth: fill ? .infinity : nil)
    }
}
