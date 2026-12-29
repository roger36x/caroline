// 按行收发 JSON：让 Python 侧的真实 Runtime 驱动真实页面适配器。只加载本地 HTML，窗口在屏幕外。
import Cocoa
import WebKit

@available(macOS 11.0, *)
final class PlanFixture: NSObject, WKNavigationDelegate {
    let view = WKWebView(frame: NSRect(x: 0, y: 0, width: 800, height: 600))
    let window = NSWindow(contentRect: NSRect(x: -10000, y: 0, width: 800, height: 600),
                          styleMask: [.borderless], backing: .buffered, defer: false)
    let world = WKContentWorld.world(name: "plan-fixture")     // 与正式宿主一样长期持有，否则编号表随它回收
    let script: String

    init(script: String, page: String) {
        self.script = script
        super.init()
        view.navigationDelegate = self
        window.contentView = view
        window.orderBack(nil)
        view.loadHTMLString(page, baseURL: URL(string: "https://plan.test/list"))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        reply(["ready": true])
        DispatchQueue.global().async {
            while let line = readLine() {
                let row = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] ?? [:]
                DispatchQueue.main.async { self.handle(row) }
            }
            exit(0)
        }
    }

    func handle(_ row: [String: Any]) {
        if let code = row["eval"] as? String {
            view.evaluateJavaScript(code) { value, _ in self.reply(["value": value ?? NSNull()]) }
        } else if let x = row["x"] as? Double, let y = row["y"] as? Double {
            // 与正式宿主相同：经 responder 链发送，不移动真实鼠标。
            let local = NSPoint(x: x, y: view.isFlipped ? y : Double(view.bounds.height) - y)
            let point = view.convert(local, to: nil)
            func mouse(_ type: NSEvent.EventType, _ clicks: Int, _ pressure: Float) -> NSEvent {
                NSEvent.mouseEvent(with: type, location: point, modifierFlags: [],
                                   timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                                   context: nil, eventNumber: 0, clickCount: clicks, pressure: pressure)!
            }
            view.mouseMoved(with: mouse(.mouseMoved, 0, 0))
            view.mouseDown(with: mouse(.leftMouseDown, 1, 1))
            view.mouseUp(with: mouse(.leftMouseUp, 1, 0))
            reply(["ok": true])
        } else {
            view.callAsyncJavaScript(script, arguments: ["command": row["command"] ?? [:], "epoch": 1],
                                     in: nil, in: world) { result in
                switch result {
                case .failure(let error): self.reply(["ok": false, "error": error.localizedDescription])
                case .success(let value): self.reply(value as? [String: Any] ?? ["ok": false, "error": "invalid"])
                }
            }
        }
    }

    func reply(_ row: [String: Any]) {
        let data = try! JSONSerialization.data(withJSONObject: row)
        FileHandle.standardOutput.write(data + Data("\n".utf8))
    }
}

if #available(macOS 11.0, *) {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    let script = try String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8)
    let page = try String(contentsOfFile: CommandLine.arguments[2], encoding: .utf8)
    let fixture = PlanFixture(script: script, page: page)
    DispatchQueue.main.asyncAfter(deadline: .now() + 60) { _ = fixture; exit(2) }
    app.run()
}
