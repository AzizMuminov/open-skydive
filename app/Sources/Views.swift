import AppKit
import SwiftUI

let gold = Color(red: 1, green: 0.8, blue: 0.2)
let page = "https://github.com/AzizMuminov/open-skydive"
let appVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"

/// What the window shows and does.
final class Setup: ObservableObject {
    @Published var access = Access()
    @Published var hasKey = false
    @Published var typing = false               // the field for the key is open
    @Published var key = ""
    @Published var note = ""                    // about the key
    @Published var checking = false
    @Published var asked: Set<Access.Kind> = []
    let agent: Agent
    var ready: Bool { hasKey && !access.needed }
    private var timer: Timer?

    init(agent: Agent) { self.agent = agent }

    func look(_ then: @escaping () -> Void = {}) {
        DispatchQueue.global(qos: .userInitiated).async {
            let a = Access.now(), k = Key.stored
            DispatchQueue.main.async {
                if a != self.access { self.access = a }
                if k != self.hasKey { self.hasKey = k }
                then()
            }
        }
    }

    /// While the window is open: a permission is given in System Settings, and macOS doesn't tell.
    func watch(_ on: Bool) {
        timer?.invalidate()
        timer = on ? Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { _ in self.look() } : nil
    }

    func allow(_ kind: Access.Kind) {
        if asked.contains(kind) { Access.openSettings(kind) } else { Access.ask(kind) }
        asked.insert(kind)
    }

    func save() {
        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard Key.looksRight(k) else { note = "That doesn't look like a key. It begins with sk-or-."; return }
        checking = true
        note = ""
        Key.check(k) { answer in
            self.checking = false
            if answer == .unknown { self.note = "OpenRouter doesn't know this key."; return }
            guard Key.store(k) else { self.note = "The Keychain didn't take the key."; return }
            self.key = ""
            self.hasKey = true
            self.typing = false
            self.agent.newKey()
            self.note = switch answer {
            case .unpaid: "Saved. This account has no credit yet, and the models need a little."
            case .unchecked: "Saved. OpenRouter couldn't be reached to check it."
            default: ""
            }
        }
    }
}

struct SetupView: View {
    @ObservedObject var setup: Setup
    @ObservedObject var agent: Agent

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 16) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 72, height: 72)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Open Skydive").font(.system(size: 26, weight: .semibold))
                    Text("Agentic computer use for your Mac").foregroundStyle(.secondary)
                }
            }
            VStack(spacing: 0) {
                keyRow
                Divider().padding(.leading, 46)
                row(.microphone, "Microphone", "Hears you. Your voice is turned into text on this Mac; only the text leaves it.")
                Divider().padding(.leading, 46)
                row(.accessibility, Control.name, "Reads the names of buttons and fields, and clicks and types for you.")
                Divider().padding(.leading, 46)
                row(.screen, "Screen Recording", "Sees what has no name. A picture goes to the model only when a step needs one.")
            }
            .background(RoundedRectangle(cornerRadius: 10).fill(Color(nsColor: .controlBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Color(nsColor: .separatorColor)))
            below
            VStack(alignment: .leading, spacing: 3) {
                Text("Everything it hears while it listens goes to OpenRouter as text, with the words on the screen, also talk that isn’t meant for it. “Listen” in the menu bar switches the microphone off.")
                    .fixedSize(horizontal: false, vertical: true)
                Link("What is sent", destination: URL(string: page + "/blob/main/docs/how-it-works.md#privacy")!).foregroundStyle(Color(nsColor: .linkColor))
            }
            .font(.system(size: 11)).foregroundStyle(.secondary)
        }
        .padding(28)
        .frame(width: 540)
    }

    private func mark(_ on: Bool) -> some View {
        Image(systemName: on ? "checkmark.circle.fill" : "circle").font(.system(size: 20)).foregroundStyle(on ? Color.green : Color.secondary.opacity(0.6)).frame(width: 22)
            .accessibilityLabel(on ? "Done" : "Still to do")
    }

    private func row(_ kind: Access.Kind, _ title: String, _ why: String) -> some View {
        HStack(alignment: .center, spacing: 12) {
            mark(setup.access[kind])
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13, weight: .medium))
                Text(kind == .accessibility && setup.access.partly ? "It is allowed for some apps only. Remove it in System Settings, add it again and choose “Override System Protections”."
                     : setup.access[kind] || !setup.asked.contains(kind) ? why : kind == .accessibility ? Control.how : Access.switchOn)
                    .font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 12)
            if !setup.access[kind] {
                Button(setup.asked.contains(kind) ? "Open Settings" : "Allow…") { setup.allow(kind) }.accessibilityLabel("Allow \(title)")
            }
        }
        .padding(12)
    }

    private var keyRow: some View {
        HStack(alignment: setup.hasKey && !setup.typing ? .center : .top, spacing: 12) {
            mark(setup.hasKey)
            VStack(alignment: .leading, spacing: 6) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("OpenRouter key").font(.system(size: 13, weight: .medium))
                    Text(setup.hasKey && !setup.typing ? "It is in your Keychain." : "Pays for the models that decide: about 1 to 5 cents a goal.").font(.system(size: 12)).foregroundStyle(.secondary)
                }
                if !setup.hasKey || setup.typing {
                    HStack(spacing: 8) {
                        SecureField("sk-or-v1-…", text: $setup.key).textFieldStyle(.roundedBorder).onSubmit { setup.save() }
                        Button(setup.checking ? "Checking…" : "Save") { setup.save() }.disabled(setup.key.isEmpty || setup.checking)
                    }
                    Link("Get a key at openrouter.ai", destination: URL(string: "https://openrouter.ai/keys")!).font(.system(size: 12))
                }
                if !setup.note.isEmpty { Text(setup.note).font(.system(size: 12)).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true) }
            }
            if setup.hasKey && !setup.typing {
                Spacer(minLength: 12)
                Button("Change…") { setup.typing = true; setup.note = "" }.accessibilityLabel("Change the OpenRouter key")
            }
        }
        .padding(12)
    }

    @ViewBuilder private var below: some View {
        if case .failed(let why) = agent.state {
            VStack(alignment: .leading, spacing: 10) {
                Text("It stopped: \(why)").font(.system(size: 12)).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                begin("Start Again", as: Settings.listen)
            }
        } else if !agent.running {
            VStack(alignment: .leading, spacing: 8) {
                begin(setup.ready && !setup.access.microphone ? "Start Without Microphone" : "Start Listening")
                if setup.ready && !setup.access.microphone { hint("You can type to it from the menu bar.") }
                if setup.ready && !Settings.started { hint("macOS then asks once more whether it may see the screen. Click Allow.") }
            }
        } else if agent.state == .loading {
            HStack(spacing: 8) { ProgressView().controlSize(.small); Text("Loading the speech model") }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                Text(agent.state == .deaf ? "There is no microphone. Choose “Type a Goal” in the menu bar, for example:" : agent.listens ? "It is listening. Say what you want done, for example:"
                     : "It is ready. Choose “Type a Goal” in the menu bar, for example:").font(.system(size: 13, weight: .medium)).fixedSize(horizontal: false, vertical: true)
                ForEach(["Find the cheapest tickets from New York to Miami on January 2nd", "What do people on Reddit say about standing desks", "Open Notes"], id: \.self) { Text("“\($0)”").foregroundStyle(.secondary) }
                hint("“Stop” stops it. You find it in the menu bar, as a pointer. If its place there is taken, open the app again: this window comes back.").padding(.top, 2)
                if setup.access.microphone && !agent.listens { begin("Start Listening") }
            }
        }
    }

    private func hint(_ words: String) -> some View {
        Text(words).font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }

    private func begin(_ title: String, as listen: Bool = true) -> some View {
        Button(title) {
            (Settings.started, Settings.listen) = (true, listen)
            agent.start(listen: listen && setup.access.microphone)
        }.buttonStyle(Golden()).disabled(!setup.ready).keyboardShortcut(.defaultAction)
    }
}

/// The one button that counts, in the pointer's colour, whether the window is in front or not.
struct Golden: ButtonStyle {
    @Environment(\.isEnabled) private var on
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 13, weight: .semibold)).foregroundStyle(.black)
            .padding(.horizontal, 18).padding(.vertical, 9)
            .background(Capsule().fill(gold.opacity(configuration.isPressed ? 0.75 : 1))).opacity(on ? 1 : 0.4)
    }
}

/// The field for typed goals: a small panel over everything, that doesn't take the front from the app one works in.
final class AskPanel: NSPanel, NSTextFieldDelegate {
    private let field = NSTextField()
    private let agent: Agent
    private var sent = false

    init(agent: Agent) {
        self.agent = agent
        super.init(contentRect: NSRect(x: 0, y: 0, width: 640, height: 64), styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: true)
        level = .floating
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        isReleasedWhenClosed = false
        hidesOnDeactivate = false
        sharingType = .none  // the agent doesn't see it
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        let back = NSVisualEffectView(frame: NSRect(x: 0, y: 0, width: 640, height: 64))
        back.material = .popover
        back.state = .active
        back.wantsLayer = true
        back.layer?.cornerRadius = 16
        back.layer?.masksToBounds = true
        let arrow = NSImageView(image: Pointer.image(24, .gold))
        arrow.frame = NSRect(x: 20, y: 20, width: 24, height: 24)
        field.frame = NSRect(x: 56, y: 17, width: 564, height: 30)
        field.isBordered = false
        field.drawsBackground = false
        field.focusRingType = .none
        field.font = .systemFont(ofSize: 22)
        field.placeholderString = "What should it do?"
        field.cell?.usesSingleLineMode = true
        field.cell?.isScrollable = true
        field.setAccessibilityLabel("Goal or command")
        field.delegate = self
        back.addSubview(arrow)
        back.addSubview(field)
        contentView = back
    }

    override var canBecomeKey: Bool { true }

    /// As long as it is open, the agent holds still: its clicks would take the keyboard away, and what it types would land here.
    func show() {
        agent.hold(true) { [self] in
            (field.stringValue, sent) = ("", false)
            if let s = NSScreen.main { setFrameOrigin(NSPoint(x: s.visibleFrame.midX - 320, y: s.visibleFrame.minY + s.visibleFrame.height * 0.7)) }
            makeKeyAndOrderFront(nil)
            makeFirstResponder(field)
        }
    }

    override func resignKey() {
        super.resignKey()
        guard isVisible else { return }
        orderOut(nil)
        if !sent { agent.hold(false) }
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy what: Selector) -> Bool {
        if what == #selector(NSResponder.cancelOperation(_:)) { close(); return true }
        guard what == #selector(NSResponder.insertNewline(_:)) else { return false }
        let words = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        sent = !words.isEmpty
        close()
        if sent { DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { self.agent.say(words) } }  // it is off the screen by then
        return true
    }

    override func close() {
        guard isVisible else { return }
        orderOut(nil)
        if !sent { agent.hold(false) }
    }
}

/// The pointer, as overlay.py draws it.
enum Pointer {
    enum Look { case plain, hollow, gold }
    static let points: [(CGFloat, CGFloat)] = [(0, 0), (0, 25.5), (6.2, 19.8), (10.6, 29.8), (15.2, 27.8), (10.9, 18.1), (19, 18.1)]

    static func image(_ size: CGFloat, _ look: Look) -> NSImage {
        let i = NSImage(size: NSSize(width: size, height: size), flipped: true) { _ in
            let k = size * 0.86 / 29.8, dx = (size - 19 * k) / 2, dy = size * 0.07, p = NSBezierPath()
            for (n, (x, y)) in points.enumerated() { let q = NSPoint(x: dx + x * k, y: dy + y * k); n == 0 ? p.move(to: q) : p.line(to: q) }
            p.close()
            p.lineJoinStyle = .round
            p.lineWidth = size / 14
            (look == .gold ? NSColor(srgbRed: 1, green: 0.8, blue: 0.2, alpha: 1) : .black).set()
            if look == .hollow { p.stroke() } else { p.fill(); if look == .plain { p.stroke() } }
            if look == .gold { NSColor(srgbRed: 0.35, green: 0.24, blue: 0, alpha: 1).setStroke(); p.lineWidth = size / 22; p.stroke() }
            return true
        }
        i.isTemplate = look != .gold
        return i
    }
}
