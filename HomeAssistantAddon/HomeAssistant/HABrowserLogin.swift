import AuthenticationServices
import UIKit

@MainActor
final class HABrowserLogin: NSObject, ASWebAuthenticationPresentationContextProviding {
    private var session: ASWebAuthenticationSession?
    private var continuation: CheckedContinuation<URL, Error>?
    private var activeID: UUID?

    func run(_ transaction: HAOAuthTransaction) async throws -> URL {
        guard session == nil, let host = transaction.configuration.callback.host else { throw HAError.setupRequired }
        let id = UUID()
        activeID = id
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { pending in
                continuation = pending
                let browser = ASWebAuthenticationSession(
                    url: transaction.authorizationURL,
                    callback: .https(host: host, path: transaction.configuration.callback.path)
                ) { [weak self] url, error in
                    let result: Result<URL, Error>
                    if let url { result = .success(url) }
                    else if (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin { result = .failure(CancellationError()) }
                    else { result = .failure(HAError.setupRequired) }
                    Task { @MainActor [weak self] in self?.finish(result, id: id) }
                }
                browser.presentationContextProvider = self
                browser.prefersEphemeralWebBrowserSession = true
                session = browser
                if Task.isCancelled {
                    finish(.failure(CancellationError()), id: id)
                } else if !browser.start() {
                    finish(.failure(HAError.setupRequired), id: id)
                }
            }
        } onCancel: {
            Task { @MainActor [weak self] in
                guard let self, self.activeID == id else { return }
                self.session?.cancel()
                self.finish(.failure(CancellationError()), id: id)
            }
        }
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            .filter { $0.activationState == .foregroundActive }
            .flatMap(\.windows).first(where: \.isKeyWindow) ?? ASPresentationAnchor()
    }

    private func finish(_ result: Result<URL, Error>, id: UUID) {
        guard activeID == id else { return }
        let pending = continuation
        activeID = nil
        continuation = nil
        session = nil
        pending?.resume(with: result)
    }
}
