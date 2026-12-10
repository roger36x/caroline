// Isolated synthetic assistant sidebar; no network or user session access.
import Cocoa
import WebKit

final class Snapshot: NSObject, WKNavigationDelegate {
    let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 260, height: 180))
    var window: NSWindow!

    override init() {
        super.init()
        window = NSWindow(contentRect: view.frame, styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = view
        window.orderFrontRegardless()
        view.navigationDelegate = self
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.evaluateJavaScript("document.fonts.status") { status, error in
            guard error == nil, status as? String == "loaded" else {
                fputs("fixture fonts not loaded\n", stderr); exit(1)
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                webView.takeSnapshot(with: nil) { image, error in
                    guard error == nil, let image = image, let data = image.tiffRepresentation,
                          let rep = NSBitmapImageRep(data: data),
                          let png = rep.representation(using: .png, properties: [:]) else {
                        fputs("native snapshot failed\n", stderr); exit(1)
                    }
                    do {
                        try png.write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
                    } catch {
                        fputs("snapshot write failed\n", stderr); exit(1)
                    }
                    webView.evaluateJavaScript("JSON.stringify(window.foldEvidence)") { value, error in
                        guard error == nil, let evidence = value as? String else {
                            fputs("fixture evidence missing\n", stderr); exit(1)
                        }
                        print(evidence)
                        exit(0)
                    }
                }
            }
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let snapshot = Snapshot()
snapshot.view.loadHTMLString(try String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8), baseURL: nil)
DispatchQueue.main.asyncAfter(deadline: .now() + 20) {
    fputs("native snapshot timed out\n", stderr); exit(1)
}
app.run()
