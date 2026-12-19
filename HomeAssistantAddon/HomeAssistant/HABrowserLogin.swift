import UIKit
import WebKit

@MainActor
final class HABrowserLogin {
    private var sheet: UINavigationController?
    private var continuation: CheckedContinuation<URL, Error>?
    private var activeID: UUID?

    func run(_ transaction: HAOAuthTransaction) async throws -> URL {
        try Task.checkCancellation()
        guard sheet == nil, let presenter = Self.presenter else { throw HAError.unavailable }
        let id = UUID()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { pending in
                continuation = pending
                activeID = id
                let page = HALoginPage(transaction: transaction) { [weak self] result in
                    self?.finish(result, id: id)
                }
                let navigation = UINavigationController(rootViewController: page)
                navigation.modalPresentationStyle = .formSheet
                navigation.isModalInPresentation = true
                sheet = navigation
                presenter.present(navigation, animated: true)
            }
        } onCancel: {
            Task { @MainActor [weak self] in self?.finish(.failure(CancellationError()), id: id) }
        }
    }

    private static var presenter: UIViewController? {
        let windows = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            .filter { $0.activationState == .foregroundActive }.flatMap(\.windows)
        guard var current = windows.first(where: \.isKeyWindow)?.rootViewController else { return nil }
        while let next = current.presentedViewController, !next.isBeingDismissed { current = next }
        return current
    }

    private func finish(_ result: Result<URL, Error>, id: UUID) {
        guard activeID == id, let pending = continuation, let sheet else { return }
        activeID = nil
        continuation = nil
        sheet.dismiss(animated: true) {
            self.sheet = nil
            pending.resume(with: result)
        }
    }
}

@MainActor
private final class HALoginPage: UIViewController, WKNavigationDelegate {
    private let transaction: HAOAuthTransaction
    private let onResult: (Result<URL, Error>) -> Void

    init(transaction: HAOAuthTransaction, onResult: @escaping (Result<URL, Error>) -> Void) {
        self.transaction = transaction
        self.onResult = onResult
        super.init(nibName: nil, bundle: nil)
    }

    required init?(coder: NSCoder) { nil }

    override func loadView() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        view = web
        web.load(URLRequest(url: transaction.authorizationURL))
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        navigationItem.title = transaction.origin.title
        navigationItem.leftBarButtonItem = UIBarButtonItem(
            systemItem: .cancel, primaryAction: UIAction { [weak self] _ in
                self?.onResult(.failure(CancellationError()))
            }
        )
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, let frame = action.targetFrame else {
            decisionHandler(.cancel)
            return
        }
        if transaction.matchesCallback(url) {
            decisionHandler(.cancel)
            if frame.isMainFrame { onResult(.success(url)) }
        } else if transaction.origin.matches(url) {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
            if frame.isMainFrame { onResult(.failure(HAError.redirect)) }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        if response.isForMainFrame, let http = response.response as? HTTPURLResponse, http.statusCode >= 400 {
            decisionHandler(.cancel)
            onResult(.failure(HAError.unexpectedPage))
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        report(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        report(error)
    }

    private func report(_ error: Error) {
        guard (error as? URLError)?.code != .cancelled else { return }
        onResult(.failure(HATransport.connectionError(error)))
    }
}
