// The Mac window for stackview studio: starts studio.py and shows it. Closing the window stops it.
import Cocoa
import WebKit

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!, web: WKWebView!
    let engine = Process(), toEngine = Pipe(), fromEngine = Pipe()
    var base: URL?, waiting: String?, loaded = false

    func info(_ k: String) -> String { Bundle.main.object(forInfoDictionaryKey: k) as? String ?? "" }

    func applicationDidFinishLaunching(_ n: Notification) {
        menu()
        web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1440, height: 880),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "stackview studio"
        window.minSize = NSSize(width: 980, height: 600)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("studio")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        start()
    }

    func start() {
        let folder = info("StudioFolder"), python = info("StudioPython")
        guard FileManager.default.fileExists(atPath: folder + "/studio.py"), FileManager.default.isExecutableFile(atPath: python) else {
            return fail("The tool's folder or Python has moved.\n\nRun macapp/build_app.sh again to make a new app.")
        }
        engine.executableURL = URL(fileURLWithPath: python)
        engine.arguments = ["-u", folder + "/studio.py", "--app"]
        engine.currentDirectoryURL = URL(fileURLWithPath: folder)
        engine.standardInput = toEngine
        engine.standardOutput = fromEngine
        engine.terminationHandler = { _ in DispatchQueue.main.async { if self.base == nil { self.fail("The engine did not start. Run  python3 studio.py  in the tool's folder to see why.") } } }
        var text = ""
        fromEngine.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil; return }
            text += String(data: d, encoding: .utf8) ?? ""
            guard self.base == nil, let line = text.split(separator: "\n").first, text.contains("\n"),
                  let u = URL(string: String(line)), u.host == "127.0.0.1" else { return }
            DispatchQueue.main.async { self.base = u; self.web.load(URLRequest(url: u)) }
        }
        do { try engine.run() } catch { fail(error.localizedDescription) }
    }

    func fail(_ t: String) {
        let a = NSAlert(); a.messageText = "stackview studio cannot start"; a.informativeText = t; a.runModal()
        NSApp.terminate(nil)
    }

    // files from Finder, or dropped on the icon
    func application(_ a: NSApplication, open urls: [URL]) { if let u = urls.first { open(u.path) } }
    func open(_ path: String) {
        guard loaded else { waiting = path; return }
        web.callAsyncJavaScript("for (let i = 0; i < 50 && !window.studioReady; i++) await new Promise(r => setTimeout(r, 100)); await openPath(p)",
                                arguments: ["p": path], in: nil, in: .page, completionHandler: nil)
    }
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) { loaded = true; if let p = waiting { waiting = nil; open(p) } }
    // stay on the local page
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler d: @escaping (WKNavigationActionPolicy) -> Void) {
        let u = a.request.url
        d(u?.host == "127.0.0.1" && u?.port == base?.port || u?.scheme == "about" ? .allow : .cancel)
    }
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo, completionHandler done: @escaping ([URL]?) -> Void) {
        let o = NSOpenPanel(); o.allowsMultipleSelection = false
        o.beginSheetModal(for: window) { r in done(r == .OK ? o.urls : nil) }
    }
    @objc func openMenu() {
        let o = NSOpenPanel(); o.allowsMultipleSelection = false
        o.beginSheetModal(for: window) { r in if r == .OK, let u = o.url { self.open(u.path) } }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ a: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ n: Notification) {
        try? toEngine.fileHandleForWriting.close()       // tells studio.py to stop and clean up
        let end = Date().addingTimeInterval(2)
        while engine.isRunning && Date() < end { usleep(50_000) }
        if engine.isRunning { engine.terminate() }
    }

    func menu() {
        let bar = NSMenu(), appItem = NSMenuItem(), fileItem = NSMenuItem(), editItem = NSMenuItem()
        let app = NSMenu(), file = NSMenu(title: "File"), edit = NSMenu(title: "Edit")
        app.addItem(withTitle: "Quit stackview studio", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        file.addItem(withTitle: "Open GDS File", action: #selector(openMenu), keyEquivalent: "o").target = self
        file.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        for (t, s, k) in [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")] {
            edit.addItem(withTitle: t, action: s, keyEquivalent: k)
        }
        appItem.submenu = app; fileItem.submenu = file; editItem.submenu = edit
        for i in [appItem, fileItem, editItem] { bar.addItem(i) }
        NSApp.mainMenu = bar
    }
}

let app = NSApplication.shared, delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
