// Disposable host page with production tab model; the user tab is a sentinel.
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let delegate = AppDelegate()
let tracked = NSHashTable<WKWebView>.weakObjects()

// Send events only to a non-activating local window, never to the system event queue.
final class ForegroundProbe: NSView {
    override var acceptsFirstResponder: Bool { true }
    var received = 0, sent = 0, failed = false
    override func keyDown(with event: NSEvent) {
        received += 1
        if event.characters != "u" { failed = true }
    }
}

extension AppDelegate {
    func startCycles() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self, name: "browser")
        let model = try! String(contentsOfFile: "app-browser.js", encoding: .utf8)
        let script = """
        const pages = [{url:'browser'}], NATIVE_BROWSER = true;
        const nb = message => window.webkit.messageHandlers.browser.postMessage(message);
        \(model)
        browserTabs.push({id:'kept',native:true}); browserActiveId = 'kept';
        browserControlState.set('kept', {status:'paused'});
        window.__browserEvent = browserApplyEvent;
        window.clean = () => browserTabs.length === 1 && browserTabs[0].id === 'kept'
            && browserActiveId === 'kept' && browserControlState.size === 1
            && browserControlState.get('kept')?.status === 'paused';
        document.title='cycles-ready';
        """
        config.userContentController.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentEnd,
                                                               forMainFrameOnly: true))
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 800, height: 600), configuration: config)
        let foreground = ForegroundProbe(frame: NSRect(x: 0, y: 600, width: 200, height: 30))
        if CommandLine.arguments.contains("--isolation") {
            window = DeskWindow(contentRect: NSRect(x: -10000, y: 0, width: 800, height: 640),
                                styleMask: [.borderless], backing: .buffered, defer: false)
            window.contentView?.addSubview(web)
            window.contentView?.addSubview(foreground)
            guard window.makeFirstResponder(foreground) else { exit(5) }
            Timer.scheduledTimer(withTimeInterval: 0.02, repeats: true) { [weak self] _ in
                guard let self = self, let key = self.nativeKeyEvents(name: "type", input: ["text": "u"])?.first else { exit(6) }
                foreground.sent += 1
                self.window.sendEvent(key.0); self.window.sendEvent(key.1)
                if self.window.firstResponder !== foreground || self.window.isKeyWindow || NSApp.isActive
                    || foreground.sent != foreground.received || self.browsers.values.contains(where: { !$0.isHidden }) {
                    foreground.failed = true
                }
            }
        }
        web.loadHTMLString("<html><body></body></html>", baseURL: URL(string: "https://fixture.test/"))
        func ready() {
            guard web.title == "cycles-ready" else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.02) { ready() }; return
            }
            ensureAppControlTimer()
            startAppControlWakeIfRequested()
            print("ready"); fflush(stdout)
            DispatchQueue.global().async {
                while let line = readLine() {
                    DispatchQueue.main.async {
                        if line == "focus" {
                            self.web.evaluateJavaScript("browserActiveId === 'kept' && browserTabs.length === 4") { ok, _ in
                                let valid = (ok as? Bool) == true && !foreground.failed && foreground.sent > 0
                                    && foreground.received == foreground.sent && self.window.firstResponder === foreground
                                print(valid ? foreground.received : -1); fflush(stdout)
                            }
                        } else if line.hasPrefix("verify:") {
                            let parts = line.split(separator: ":")
                            guard parts.count == 4, let view = self.browsers[String(parts[1])],
                                  let n = Int(parts[3]), ["a", "b", "c"].contains(String(parts[2])),
                                  view.isHidden, !view.configuration.websiteDataStore.isPersistent,
                                  self.browsers.count == 3, self.appControlIsolated.count == 3 else { exit(7) }
                            tracked.add(view)
                            view.evaluateJavaScript("window.verify('\(parts[2])', \(n))") { result, _ in
                                print((result as? Bool) == true ? "ok" : "wrong-state"); fflush(stdout)
                            }
                        } else if line.hasPrefix("pause:") || line.hasPrefix("resume:") {
                            let id = String(line.split(separator: ":")[1])
                            if line.hasPrefix("pause:") { self.pauseAppControl(id: id, reason: "tab_switched") }
                            else { self.resumeAppControl(id: id) }
                            print(self.appControlPaused.contains(id) ? "paused" : "resuming"); fflush(stdout)
                        } else if line == "track", self.browsers.count == 1, let view = self.browsers.values.first,
                           view.isHidden && !view.configuration.websiteDataStore.isPersistent {
                            tracked.add(view)
                            print("tracked"); fflush(stdout)
                        } else if line == "check" {
                            let entries: [Int] = [self.browsers.count, self.browserTabIds.count, self.browserModes.count,
                                self.browserLastUsed.count, self.browserObservations.count, self.appControlEpochs.count,
                                self.browserNavigations.count, self.browserNavigationErrors.count,
                                self.appControlLeases.count, self.appControlAgentLeases.count,
                                self.appControlIsolated.count, self.appControlAllowedMainFrameHosts.count,
                                self.appControlPaused.count, self.appControlPauseReason.count,
                                self.appControlLastTouch.count, self.appControlNativeInputUntil.count]
                            self.web.evaluateJavaScript("window.clean()") { value, _ in
                                let clean = (value as? Bool) == true && !foreground.failed && entries.allSatisfy { $0 == 0 }
                                print(clean ? "clean:\(tracked.allObjects.count)" : "stale:\(entries)")
                                fflush(stdout)
                            }
                        } else { print("unexpected"); fflush(stdout) }
                    }
                }
                DispatchQueue.main.async { exit(0) }
            }
        }
        ready()
    }
}
delegate.startCycles()
RunLoop.main.run()
