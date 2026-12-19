// Compiled with the production adapter and navigation helpers by test_app_control_webkit.py.
// No network, UI window, credentials, or connection to a running Caroline instance.
import Cocoa
import WebKit

@available(macOS 11.0, *)
final class NavigationFixture: NSObject, WKNavigationDelegate, WKURLSchemeHandler {
    let appControlWorld = WKContentWorld.world(name: "navigation-fixture")
    var browsers: [String: WKWebView] = [:]
    var appControlEpochs: [String: Int] = [:]
    let appControlPaused = Set<String>()
    func appControlLease(_ id: String) -> String? { id == "test" ? "fixture-lease" : nil }
    var browserNavigations: [String: WKNavigation] = [:]
    var browserNavigationErrors: [String: String] = [:]
    let script = try! String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8)
    var beforeSnapshot = ""
    var previousSample: String?
    func appControlDOMScript() -> String { beforeSnapshot + "\n" + script }
    var remaining = 100
    var view: WKWebView { browsers["test"]! }

    // INSERT_PRODUCTION_METHODS

    func start() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.setURLSchemeHandler(self, forURLScheme: "fixture")
        browsers["test"] = WKWebView(frame: NSRect(x: 0, y: 0, width: 640, height: 480), configuration: config)
        view.navigationDelegate = self
        view.load(URLRequest(url: URL(string: "about:blank")!))
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        task.didFailWithError(URLError(.cannotConnectToHost))
    }
    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
    func webView(_ wv: WKWebView, didStartProvisionalNavigation nav: WKNavigation!) {
        updateBrowserNavigation(wv, nav, "start")
    }
    func webView(_ wv: WKWebView, didCommit nav: WKNavigation!) {
        appControlEpochs["test", default: 0] += 1
        updateBrowserNavigation(wv, nav, "commit")
    }
    func webView(_ wv: WKWebView, didFinish nav: WKNavigation!) {
        updateBrowserNavigation(wv, nav, "finish")
        if wv.url?.absoluteString == "about:blank" { inspect("immediate", 0) }
        if let stale = previousSample {
            previousSample = nil
            // Feed the previous document's sample to a fresh snapshot at the same URL.
            let encoded = try! JSONEncoder().encode(stale)
            beforeSnapshot = "command.settle_sample = \(String(decoding: encoded, as: UTF8.self));"
            inspect("sameURL", 1500)
        }
    }
    func webView(_ wv: WKWebView, didFailProvisionalNavigation nav: WKNavigation!, withError error: Error) {
        updateBrowserNavigation(wv, nav, "fail")
        inspect("failed", 500)
    }
    func inspect(_ op: String, _ budget: Double) {
        runBrowserAdapter(op, "test", view, kind: "inspect", name: "document", input: ["settle_ms": budget], summary: nil)
    }
    func finishAppControl(_ op: String, ok: Bool, output: Any? = nil, error: String = "", observationVersion: String = "") {
        let out = output as? [String: Any] ?? [:]
        let timing = out["read_timing"] as? [String: Int]
        guard timing?["adapter_ms"] != nil else { fail("\(op): missing timing: \(error)") }
        switch op {
        case "immediate", "timeout":
            guard !ok, error == "navigation_pending", observationVersion.isEmpty,
                  out["nodes"] == nil, out["settled"] as? Bool != true else { fail("blank accepted") }
            if op == "immediate" {
                remaining -= 1
                if remaining > 0 { inspect("immediate", 0) } else { inspect("timeout", 450) }
            } else {
                guard (timing?["settle_ms"] ?? 0) >= 440 else { fail("two blank samples ended wait") }
                inspect("delayed", 3000)
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                    self.view.loadHTMLString("<html><title>Empty</title><body></body></html>",
                                             baseURL: URL(string: "https://fixture.test/empty"))
                }
            }
        case "delayed":
            guard ok, out["settled"] as? Bool == true, out["title"] as? String == "Empty",
                  out["url"] as? String == "https://fixture.test/empty", appControlEpochs["test"] == 2,
                  observationVersion.hasPrefix("2:") else { fail("delayed load: \(error) version=\(observationVersion)") }
            inspect("redirect", 3000)
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                self.view.loadHTMLString("<html><title>Other</title><body></body></html>",
                                         baseURL: URL(string: "https://fixture.test/other"))
            }
        case "redirect":
            guard ok, out["settled"] as? Bool == true, out["title"] as? String == "Other",
                  observationVersion.hasPrefix("3:"), (timing?["settle_ms"] ?? 0) >= 300 else { fail("mixed samples") }
            // Simulate a 1 ms drift between the settled sample and the actual read.
            beforeSnapshot = "Object.defineProperty(performance, 'timeOrigin', {value: performance.timeOrigin + 1, configurable: true});"
            inspect("clockDrift", 1500)
        case "clockDrift":
            guard ok, out["settled"] as? Bool == true, observationVersion.hasPrefix("3:") else {
                fail("clock drift mistaken for navigation: \(error)")
            }
            beforeSnapshot = "delete globalThis.__deskSettleIdentity;"
            inspect("missingIdentity", 1500)
        case "missingIdentity":
            guard !ok, error == "navigation_pending", out["nodes"] == nil, observationVersion.isEmpty else {
                fail("missing document identity accepted")
            }
            waitForPageSettled(view, resourceId: "test", budget: 1.5) { sample in
                guard let sample = sample, !sample.isEmpty else { self.fail("no sample before reload") }
                self.previousSample = sample
                self.view.loadHTMLString("<html><title>Other</title><body></body></html>",
                                         baseURL: URL(string: "https://fixture.test/other"))
            }
        case "sameURL":
            guard !ok, error == "navigation_pending", out["nodes"] == nil, observationVersion.isEmpty,
                  appControlEpochs["test"] == 4 else { fail("stale sample accepted after reload") }
            beforeSnapshot = ""
            inspect("fresh", 1500)
        case "fresh":
            guard ok, out["settled"] as? Bool == true, observationVersion.hasPrefix("4:"),
                  out["url"] as? String == "https://fixture.test/other" else { fail("fresh read after reload") }
            beforeSnapshot = "document.body.appendChild(document.createElement('p'));"
            inspect("lateRender", 1500)
        case "lateRender":
            guard ok, out["settled"] as? Bool == false else { fail("render mistaken for navigation") }
            beforeSnapshot = "location.hash = 'changed';"
            inspect("route", 1500)
        case "route":
            guard !ok, error == "navigation_pending", out["nodes"] == nil else { fail("stale route accepted") }
            beforeSnapshot = ""
            view.load(URLRequest(url: URL(string: "fixture://offline/fail")!))
        case "failed":
            guard !ok, error == "navigation_failed", out["nodes"] == nil else { fail("prior page leaked") }
            print("navigation-ok")
            exit(0)
        default: fail("unexpected read")
        }
    }
    func fail(_ message: String) -> Never {
        FileHandle.standardError.write(Data(message.utf8))
        exit(1)
    }
}

if #available(macOS 11.0, *) {
    _ = NSApplication.shared
    let fixture = NavigationFixture()
    fixture.start()
    DispatchQueue.main.asyncAfter(deadline: .now() + 25) { fixture.fail("timeout") }
    RunLoop.main.run()
}
