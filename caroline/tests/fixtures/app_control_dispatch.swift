// Appended to the real macOS shell instead of its application launch code.
// Only nonpersistent local HTML, no window, backend supervisor or installed profile.
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let delegate = AppDelegate()

extension AppDelegate {
    func prepareBench() {
        if CommandLine.arguments.contains("--idle") {
            ensureAppControlTimer()
            startAppControlWakeIfRequested()
            print("ready"); fflush(stdout)
            DispatchQueue.global().async {
                _ = readLine()
                DispatchQueue.main.async { exit(0) }
            }
            return
        }
        func page(_ key: String) -> WKWebView {
            let config = WKWebViewConfiguration()
            config.websiteDataStore = .nonPersistent()
            let view = BrowserWebView(frame: NSRect(x: 0, y: 0, width: 800, height: 600), configuration: config)
            view.isHidden = true
            view.navigationDelegate = self
            view.loadHTMLString("""
                <title>\(key)</title><button id='submit' data-app-control-surface-id='navigation' data-app-control-item='home'>\(key)</button>
                <span id='tick'></span><script>
                  window.clickCount = 0;
                  document.querySelector('#submit').onclick = () => { window.clickCount += 1; };
                </script>
                """, baseURL: URL(string: "https://\(key).test/"))
            return view
        }
        // The fixture creates these views itself, instead of using the product open path.
        for key in ["a", "b"] {
            guard let lease = readLine(), !lease.isEmpty else { exit(4) }
            appControlAgentLeases[key] = lease
        }
        web = page("desk")
        for key in ["a", "b"] {
            browsers[key] = page(key)
            appControlIsolated.insert(key)
            browserLastUsed[key] = Date()
        }
        func ready() {
            guard web.title == "desk", browsers["a"]?.title == "a", browsers["b"]?.title == "b",
                  !web.isLoading, !browsers.values.contains(where: { $0.isLoading }) else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.02) { ready() }; return
            }
            if CommandLine.arguments.contains("--load") {
                // Page-side timers can be throttled in hidden tabs. Bound injection
                // to one outstanding mutation per view and verify the DOM counters.
                var busy = Set<String>()
                Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
                    guard let self = self else { return }
                    for (key, view) in self.browsers where !busy.contains(key) {
                        busy.insert(key)
                        view.evaluateJavaScript("{ let t=document.querySelector('#tick'); t.textContent=Number(t.textContent)+1; }") { _, error in
                            if error != nil { exit(3) }
                            busy.remove(key)
                        }
                    }
                }
            }
            ensureAppControlTimer()
            startAppControlWakeIfRequested()
            print("ready"); fflush(stdout)
            DispatchQueue.global().async {
                while let line = readLine() {
                    if line == "end" { break }
                    DispatchQueue.main.async {
                        if line == "pause-test" {
                            self.pauseAppControl(id: "a", reason: "tab_switched")
                            print(self.appControlPaused.contains("a") ? "paused" : "not-paused"); fflush(stdout)
                            return
                        }
                        if line == "resume-test" {
                            self.resumeAppControl(id: "a")
                            print("resuming"); fflush(stdout)
                            return
                        }
                        if line == "node-count", #available(macOS 11.0, *) {
                            self.browsers["a"]?.callAsyncJavaScript("return globalThis.__deskAgentControl.nodes.size",
                                arguments: [:], in: nil, in: self.appControlWorld) { result in
                                    print((try? result.get()) as? Int ?? -1); fflush(stdout)
                                }
                            return
                        }
                        if ["normal", "stale", "overflow", "private", "replace", "report", "root-swap", "duplicate",
                            "occluded", "covered-page", "long-label", "option-swap", "reset", "hash-change"].contains(line) {
                            let prepare = """
                              (() => {
                                document.body.innerHTML = `<select id="period"><option value="old">Previous</option>
                                  <option value="month">Month</option></select>
                                  <section id="results" hidden><button>View details</button><button disabled>Archive</button></section>
                                  <button>Outside scope</button>`;
                                const group = document.querySelector('#results'), period = document.querySelector('#period');
                                window.changes = 0;
                                if ('\(line)' === 'stale') group.hidden = false;
                                if ('\(line)' === 'private') group.append(document.createElement('input'));
                                period.addEventListener('change', () => {
                                  window.changes++;
                                  if ('\(line)' === 'replace') period.replaceWith(period.cloneNode(true));
                                  group.hidden = false;
                                  switch ('\(line)') {
                                    case 'root-swap': group.replaceWith(group.cloneNode(true)); break;
                                    case 'duplicate': group.after(group.cloneNode(true)); break;
                                    case 'option-swap': period.options[1].replaceWith(period.options[1].cloneNode(true)); period.value = 'month'; break;
                                    case 'reset': period.value = 'old'; break;
                                    case 'hash-change': location.hash = location.hash === '#a' ? 'b' : 'a'; break;
                                    case 'long-label': group.firstChild.textContent = 'x'.repeat(121); break;
                                    case 'occluded': group.style.position = 'relative';
                                    case 'covered-page': group.insertAdjacentHTML('beforeend', '<div style="position:absolute;inset:0;background:white"></div>'); break;
                                  }
                                });
                                return 'prepared';
                              })()
                            """
                            let report = "[window.changes, document.querySelector('#period').value, document.querySelector('#results').hidden].join(':')"
                            self.browsers["a"]?.evaluateJavaScript(line == "report" ? report : prepare) { value, _ in
                                print(value as? String ?? "invalid"); fflush(stdout)
                            }
                            return
                        }
                        if ["clicks", "ticks-a", "ticks-b"].contains(line) {
                            let key = line == "ticks-b" ? "b" : "a"
                            let code = line == "clicks" ? "window.clickCount" : "Number(document.querySelector('#tick').textContent)"
                            self.browsers[key]?.evaluateJavaScript(code) { value, _ in
                                print(value as? Int ?? -1); fflush(stdout)
                            }
                            return
                        }
                        self.deskControlResourceId = "desk-window:fixture:navigation"
                        self.deskControlSessionId = "fixture"
                        self.appControlLeases[self.deskControlResourceId] = line
                        print("desk"); fflush(stdout)
                    }
                }
                DispatchQueue.main.async { exit(0) }
            }
        }
        ready()
    }
}
delegate.prepareBench()
RunLoop.main.run()
