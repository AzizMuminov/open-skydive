import AppKit
import Combine
import SwiftUI

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate {
    let agent = Agent()
    lazy var setup = Setup(agent: agent)
    lazy var ask = AskPanel { [weak self] in self?.agent.say($0) }
    var item: NSStatusItem!
    var window: NSWindow?
    var changes: Set<AnyCancellable> = []

    func applicationDidFinishLaunching(_ note: Notification) {
        signal(SIGPIPE, SIG_IGN)  // the agent can end while something is written to it
        NSApp.mainMenu = editMenu()
        if misplaced() { return }
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let menu = NSMenu()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        agent.$state.receive(on: RunLoop.main).sink { [weak self] in self?.draw($0) }.store(in: &changes)
        setup.look { [self] in
            if setup.ready { agent.start(listen: setup.access.microphone && Settings.listen) } else { open() }
        }
    }

    /// From the disk image, or from the folder where macOS runs a downloaded app that hasn't been moved, permissions don't last.
    private func misplaced() -> Bool {
        guard (try? Bundle.main.bundleURL.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true else { return false }
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = "Move Open Skydive to your Applications folder first"
        a.informativeText = "Drag it there from the disk image, then open it from there. macOS keeps its permissions only for an app that stays in its place."
        a.runModal()
        NSApp.terminate(nil)
        return true
    }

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
        let look: Pointer.Look = switch s { case .working, .waiting: .gold; case .off, .muted, .loading, .failed: .hollow; default: .plain }
        item.button?.image = Pointer.image(18, look)
        item.button?.setAccessibilityLabel("Open Skydive: " + words(s))
        if case .failed = s { setup.look { [self] in if !setup.ready { open() } } }  // a permission was taken away, say
    }

    func words(_ s: Agent.State) -> String {
        switch s {
        case .off: "Off"
        case .loading: "Loading…"
        case .listening: "Listening"
        case .muted: "Ready, microphone off"
        case .hearing: "Hearing you"
        case .working: "Working" + (agent.said.isEmpty ? "" : ": “\(short(agent.said))”")
        case .waiting: "Waiting for your yes"
        case .failed(let why): "It stopped: \(short(why))"
        }
    }

    private func short(_ s: String) -> String { s.count > 60 ? s.prefix(58) + "…" : s }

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
        add("Stop What It’s Doing", #selector(stop), on: agent.state == .working)
        add("Listen", #selector(listen), on: agent.state != .loading, tick: agent.listens)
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
    @objc func type() { ask.show() }
    @objc func listen() {
        guard setup.ready, setup.access.microphone || agent.listens else { open(); return }
        Settings.listen = !agent.listens
        if agent.running { agent.listen(Settings.listen) } else { agent.start(listen: true) }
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
        guard agent.running else { return }
        let was = agent.listens  // it reads the setting as it starts
        agent.end { self.agent.start(listen: was) }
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
let app = App()
if let n = CommandLine.arguments.firstIndex(of: "--pictures"), CommandLine.arguments.count > n + 1 {
    pictures(into: CommandLine.arguments[n + 1])
    exit(0)
}
NSApplication.shared.delegate = app
NSApplication.shared.run()
