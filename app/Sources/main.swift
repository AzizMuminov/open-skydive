import AppKit
import Combine
import SwiftUI

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate {
    let agent = Agent()
    lazy var setup = Setup(agent: agent)
    lazy var ask = AskPanel(agent: agent)
    var item: NSStatusItem!
    var clicks: Any?
    var isOpen = false              // the menu
    var window: NSWindow?
    var changes: Set<AnyCancellable> = []
    var reasons: Set<String> = []   // why nobody is there: the screen is locked, somebody else uses this Mac
    var wasListening = false        // when that began

    func applicationDidFinishLaunching(_ note: Notification) {
        signal(SIGPIPE, SIG_IGN)  // the agent can end while something is written to it
        NSApp.mainMenu = editMenu()
        if misplaced() || another() { return }
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let menu = NSMenu()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        // The agent's hands are still before the menu opens: macOS gives it the keyboard a moment before it says so (menuWillOpen),
        // and a letter typed in that moment would be lost
        clicks = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] e in
            guard let self, e.window === item.button?.window else { return e }
            agent.hold(for: .menu)
            DispatchQueue.main.async { if !self.isOpen { self.agent.letGo(for: .menu) } }  // (it didn't open: the icon was moved)
            return e
        }
        agent.$state.receive(on: RunLoop.main).sink { [weak self] in self?.draw($0) }.store(in: &changes)
        agent.trouble = { [weak self] in self?.lost() }
        let here = NSWorkspace.shared.notificationCenter, screen = DistributedNotificationCenter.default()
        for (center, why, gone, back) in [(here, "another user", NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.sessionDidBecomeActiveNotification),
                                          (screen as NotificationCenter, "locked", Notification.Name("com.apple.screenIsLocked"), Notification.Name("com.apple.screenIsUnlocked"))] {
            center.addObserver(forName: gone, object: nil, queue: .main) { [weak self] _ in self?.away(why) }
            center.addObserver(forName: back, object: nil, queue: .main) { [weak self] _ in self?.returned(why) }
        }
        DistributedNotificationCenter.default().addObserver(self, selector: #selector(otherKeyboard), name: Keyboard.changed, object: nil, suspensionBehavior: .deliverImmediately)
        setup.look { [self] in
            if setup.ready && Settings.started { agent.start(listen: setup.access.microphone && Settings.listen) } else { open() }
        }
    }

    /// Where it can't work: on the disk image, or in the folder where macOS runs a downloaded app that hasn't been moved, permissions
    /// don't last. And with a " in its path, Apple's compiler for the graphics chip, which the speech model needs, fails.
    private func misplaced() -> Bool {
        let quote = Bundle.main.bundlePath.contains("\"")
        guard quote || App.readOnly(Bundle.main.bundleURL) else { return false }
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = "Move Open Skydive to your Applications folder first"
        a.informativeText = quote ? "It can’t work in a folder or on a disk whose name has a quotation mark (\") in it."
            : "Drag it there from the disk image, then open it from there. macOS keeps its permissions only for an app that stays in its place."
        a.runModal()
        NSApp.terminate(nil)
        return true
    }

    private static func readOnly(_ place: URL) -> Bool { (try? place.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true }

    /// A second copy brings the first one to the front, and goes: two would both use the mouse.
    private func another() -> Bool {
        guard let me = Bundle.main.bundleIdentifier, let other = NSRunningApplication.runningApplications(withBundleIdentifier: me).first(where: { $0 != .current }),
              let place = other.bundleURL else { return false }
        if App.readOnly(place) { other.forceTerminate(); return false }  // that one only shows the message above
        NSWorkspace.shared.openApplication(at: place, configuration: .init()) { _, _ in DispatchQueue.main.async { NSApp.terminate(nil) } }
        return true
    }

    /// The screen is locked, or somebody else uses this Mac: nothing is heard, and nothing is done unseen.
    private func away(_ why: String) {
        reasons.insert(why)
        agent.stop()
        if agent.listens { wasListening = true; agent.listen(false) }
    }

    private func returned(_ why: String) {
        reasons.remove(why)
        guard reasons.isEmpty else { return }
        if wasListening, agent.running { agent.listen(true) }
        wasListening = false
    }

    @objc private func otherKeyboard() { agent.newKeyboard() }

    /// It couldn't do something. If a permission was taken away, the window shows which.
    private func lost() { setup.look { [self] in if !setup.ready { open() } } }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool { open(); return false }

    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        guard agent.running else { return .terminateNow }
        agent.end { NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    // ------------------------------------------------------------ the window

    @objc func open() {
        if window == nil {
            let w = NSWindow(contentViewController: NSHostingController(rootView: SetupView(setup: setup, agent: agent)))
            w.title = "Open Skydive"
            w.styleMask = [.titled, .closable, .miniaturizable]
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.setContentSize(w.contentView!.fittingSize)
            w.center()
            window = w
        }
        NSApp.setActivationPolicy(.regular)  // in the Dock as long as the window is open
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
        setup.look()
        setup.watch(true)
    }

    func windowWillClose(_ note: Notification) {
        setup.watch(false)
        NSApp.setActivationPolicy(.accessory)
    }

    // ------------------------------------------------------------ the menu bar

    private func draw(_ s: Agent.State) {
        let look: Pointer.Look = switch s { case .working, .waiting: .gold; case .off, .muted, .deaf, .loading, .opening, .failed: .hollow; default: .plain }
        item.button?.image = Pointer.image(18, look)
        item.button?.setAccessibilityLabel("Open Skydive: " + words(s))
        if case .failed = s { setup.look { [self] in open() } }  // the reason is there, and "Start Again"
    }

    func words(_ s: Agent.State) -> String {
        switch s {
        case .off: "Off"
        case .loading: "Loading…"
        case .opening: "Ready, the microphone is going on…"
        case .listening: "Listening"
        case .muted: "Ready, microphone off"
        case .deaf: "Ready, but there is no microphone"
        case .hearing: "Hearing you"
        case .working: "Working" + (agent.said.isEmpty ? "" : ": “\(short(agent.said))”")
        case .waiting: "Waiting for your answer"
        case .failed(let why): "It stopped: \(short(why))"
        }
    }

    private func short(_ s: String) -> String { s.count > 60 ? s.prefix(58) + "…" : s }

    // As long as the menu is open, the agent holds still. (What was chosen in it comes first: Stop, or the field, which goes on holding.)
    func menuWillOpen(_ menu: NSMenu) {
        isOpen = true
        agent.hold(for: .menu)
    }

    func menuDidClose(_ menu: NSMenu) {
        isOpen = false
        DispatchQueue.main.async { self.agent.letGo(for: .menu) }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        func add(_ title: String, _ does: Selector?, key: String = "", on: Bool = true, tick: Bool = false) {
            let i = NSMenuItem(title: title, action: does, keyEquivalent: key)
            i.target = self
            i.isEnabled = on && does != nil
            i.state = tick ? .on : .off
            menu.addItem(i)
        }
        add(words(agent.state), nil)
        if !agent.tells.isEmpty, agent.running { add(short(agent.tells), nil) }
        menu.addItem(.separator())
        add("Stop What It’s Doing", #selector(stop), on: agent.running)
        add("Listen", #selector(listen), on: agent.ready || !agent.running, tick: agent.listens)
        add("Type a Goal…", #selector(type), on: setup.ready)
        menu.addItem(.separator())
        add("Setup…", #selector(open))
        add("What You Can Say", #selector(help))
        add("Show What It Has Learned", #selector(learned))
        add("Keep a Log with Screenshots", #selector(log), tick: Settings.log)
        if FileManager.default.fileExists(atPath: Agent.logs.path) { add("Show the Log", #selector(showLog)) }
        menu.addItem(.separator())
        add("About Open Skydive \(appVersion)", #selector(about))
        add("Quit Open Skydive", #selector(quit), key: "q")
        setup.look()
    }

    @objc func stop() { agent.stop() }
    @objc func type() { Settings.started = true; ask.show() }
    @objc func listen() {
        if agent.listens { Settings.listen = false; agent.listen(false); return }  // (off first, whatever else is missing)
        guard setup.ready, setup.access.microphone else { open(); return }
        (Settings.started, Settings.listen) = (true, true)
        agent.start(listen: true)
    }
    @objc func help() { NSWorkspace.shared.open(URL(string: page + "/blob/main/docs/commands.md")!) }
    @objc func learned() {
        let d = Agent.data.appendingPathComponent("my_recipes")
        try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        NSWorkspace.shared.open(d)
    }
    @objc func showLog() { NSWorkspace.shared.open(Agent.logs) }
    @objc func log() {
        Settings.log.toggle()
        agent.keepLog(Settings.log)
    }
    @objc func about() {
        NSApp.activate(ignoringOtherApps: true)
        NSApp.orderFrontStandardAboutPanel(options: [.credits: NSAttributedString(string: "Agentic computer use for your Mac.\nAn independent project, not affiliated with OpenAI or its Skydive.\n" + page, attributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor])])
    }
    @objc func quit() { NSApp.terminate(nil) }

    /// An app in the menu bar shows no menus, but without them Command-V doesn't work in its fields.
    private func editMenu() -> NSMenu {
        let bar = NSMenu()
        for (title, items) in [("Open Skydive", [("Close", #selector(NSWindow.performClose(_:)), "w"), ("Quit Open Skydive", #selector(NSApplication.terminate(_:)), "q")]),
                               ("Edit", [("Undo", Selector(("undo:")), "z"), ("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])] {
            let i = NSMenuItem(), m = NSMenu(title: title)
            for (t, does, key) in items { m.addItem(NSMenuItem(title: t, action: does, keyEquivalent: key)) }
            i.submenu = m
            bar.addItem(i)
        }
        return bar
    }
}

if CommandLine.arguments.contains("--access") {  // (Access.now)
    print(String(decoding: try! JSONEncoder().encode(Access.here()), as: UTF8.self))
    exit(0)
}
if let n = CommandLine.arguments.firstIndex(of: "--keys") {  // (app/check.py) with the layout of this name
    print(String(decoding: try! JSONSerialization.data(withJSONObject: Keyboard.keys(of: CommandLine.arguments.dropFirst(n + 1).first)), as: UTF8.self))
    exit(0)
}
let app = App()
if let n = CommandLine.arguments.firstIndex(of: "--pictures"), CommandLine.arguments.count > n + 1 {
    pictures(into: CommandLine.arguments[n + 1])
    exit(0)
}
NSApplication.shared.delegate = app
NSApplication.shared.run()
