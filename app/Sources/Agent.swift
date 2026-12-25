import Foundation
import Security

/// The agent: the Python program in this app, started as its helper, so macOS counts what it does as done by Open Skydive.
/// How the two talk is described in link.py.
final class Agent: ObservableObject {
    enum State: Equatable {
        case off                // not running
        case loading, opening, listening, muted, deaf, hearing, working, waiting
        case failed(String)     // it ended by itself: why
    }

    /// One start of the agent, until its end. What still comes of an earlier one counts no more.
    private final class Run {
        let process = Process(), into = Pipe(), out = Pipe(), err = Pipe()
        var errors: [String] = []           // the last lines that are no message to the app
        var ready = false                   // it takes what it is told
        var silent = false, over = false    // its last line has come; it has ended
    }

    @Published private(set) var state = State.off
    @Published private(set) var said = ""       // what it heard last
    @Published private(set) var tells = ""      // what it said last, on the screen
    var trouble: () -> Void = {}                // called when it couldn't do something: a permission may be gone
    private var run: Run?
    private var quiet = false                   // the microphone is switched off
    private var asked: [String] = []            // typed while it was still loading
    private var holders: Set<Holder> = []       // for whom its hands are still
    private let stillNow = DispatchSemaphore(value: 0)
    private var whenEnded: (() -> Void)?
    private var awake: NSObjectProtocol?        // macOS slows down apps that show no window

    var running: Bool { run != nil }
    var ready: Bool { run?.ready ?? false }
    var listens: Bool { running && !quiet }

    static let resources = Bundle.main.resourceURL!
    static let data = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Open Skydive")
    static var logs: URL { data.appendingPathComponent("logs") }

    func start(listen: Bool) {
        guard !running else { if ready { self.listen(listen) }; return }
        let r = Run(), p = r.process, here = Agent.resources
        p.executableURL = here.appendingPathComponent("python/bin/python3.13")
        // -E -s: only what is in the app counts, whatever Python settings this Mac has. -B: never write into the app
        p.arguments = ["-E", "-s", "-B", "-u", "-X", "utf8", "-W", "ignore", here.appendingPathComponent("agent/agent.py").path, "--app", listen ? "listen" : "off"]
        p.currentDirectoryURL = here
        p.environment = environment()
        p.standardInput = r.into
        p.standardOutput = r.out
        p.standardError = r.err
        p.terminationHandler = { [weak self] _ in DispatchQueue.main.async { r.over = true; self?.ended(r) } }
        (run, quiet, said, tells, state) = (r, !listen, "", "", .loading)
        Output.next()
        awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "It listens and works for its user")
        DispatchQueue.global(qos: .userInitiated).async {
            let whole = Agent.whole()
            DispatchQueue.main.async { [self] in
                guard run === r else { return }  // ended meanwhile
                guard whole else { fail("Its files were changed. Download it again."); return }
                do { try p.run() } catch { fail("It couldn't be started: \(error.localizedDescription)"); return }
                Agent.read(r.err, atOnce: { [stillNow] in if $0.contains("\"held\": true") { stillNow.signal() } },
                           each: { [weak self] in self?.hear($0, of: r) }, last: { [weak self] in r.silent = true; self?.ended(r) })
                Agent.read(r.out, each: { Output.keep($0) })
            }
        }
    }

    /// Whether the app's files are the ones that were signed: a program that changes one would get this app's permissions.
    private static func whole() -> Bool {
        var code: SecStaticCode?
        guard SecStaticCodeCreateWithPath(Bundle.main.bundleURL as CFURL, [], &code) == errSecSuccess, let code else { return false }
        return SecStaticCodeCheckValidity(code, [], nil) == errSecSuccess
    }

    private func environment() -> [String: String] {
        let mine = ProcessInfo.processInfo.environment
        var e = mine.filter { ["HOME", "USER", "LOGNAME", "TMPDIR", "__CF_USER_TEXT_ENCODING"].contains($0.key) }
        e["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        e["LANG"] = "en_US.UTF-8"
        // for the program that it starts itself, which draws the pointer: like -B and -s
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        e["PYTHONNOUSERSITE"] = "1"
        // the sound library in the app, not one that lies in the person's folders
        e["DYLD_FALLBACK_LIBRARY_PATH"] = Agent.resources.appendingPathComponent("python/lib/python3.13/site-packages/_sounddevice_data/portaudio-binaries").path + ":/usr/lib"
        e["WHISPER_MODEL"] = Agent.resources.appendingPathComponent("whisper-base").path
        e["HF_HUB_OFFLINE"] = "1"
        e["SKYDIVE_RECIPES"] = Agent.data.appendingPathComponent("my_recipes").path
        e["SKYDIVE_MEMORY"] = Agent.data.appendingPathComponent("my_memory").path
        e["SKYDIVE_LOGS"] = Agent.logs.path
        e["AGENT_LOG"] = Settings.log ? "1" : "0"
        return e
    }

    /// Calls `each` on the main thread with every whole line that comes, and `last` after the last one. `atOnce`: on this one.
    private static func read(_ pipe: Pipe, atOnce: @escaping (String) -> Void = { _ in }, each: @escaping (String) -> Void, last: @escaping () -> Void = {}) {
        Thread.detachNewThread {
            let from = pipe.fileHandleForReading.fileDescriptor
            var rest = Data(), part = [UInt8](repeating: 0, count: 65536)
            while true {  // (read(2): FileHandle raises an exception that Swift can't catch)
                let n = Darwin.read(from, &part, part.count)
                if n < 0 && errno == EINTR { continue }
                if n <= 0 { break }
                rest.append(contentsOf: part[0..<n])
                var lines: [String] = []
                while let end = rest.firstIndex(of: 10) {
                    lines.append(String(decoding: rest[rest.startIndex..<end], as: UTF8.self))
                    rest.removeSubrange(rest.startIndex...end)
                }
                lines.forEach(atOnce)
                if !lines.isEmpty { DispatchQueue.main.async { lines.forEach(each) } }
            }
            let end = String(decoding: rest, as: UTF8.self)
            DispatchQueue.main.async { if !end.isEmpty { each(end) }; last() }
            withExtendedLifetime(pipe) {}
        }
    }

    private func hear(_ line: String, of r: Run) {
        guard r === run else { return }
        guard line.hasPrefix("\u{1e}"), let d = try? JSONSerialization.jsonObject(with: Data(line.dropFirst().utf8)) as? [String: Any] else {
            if !line.trimmingCharacters(in: .whitespaces).isEmpty { r.errors = Array((r.errors + [line]).suffix(12)); Output.keep(line) }
            return
        }
        if let s = d["said"] as? String { said = s }
        if let s = d["tells"] as? String { tells = s }
        switch d["state"] as? String {
        case "opening": state = .opening; quiet = false
        case "listening": state = .listening; quiet = false
        case "off": state = .muted; quiet = true
        case "deaf": state = .deaf
        case "hearing": state = .hearing
        case "working": state = .working
        case "waiting": state = .waiting
        default: break
        }
        if d["trouble"] != nil { trouble() }
        if !r.ready, state != .loading {  // ready for the first time
            r.ready = true
            newKeyboard()
            if !holders.isEmpty { send(["hold": true]) }
            asked.forEach { send(["say": $0]) }
            asked = []
        }
    }

    /// It has ended once its process has and its last line was read. (The program that draws the pointer can hold the line open.)
    private func ended(_ r: Run) {
        guard r === run, r.over else { return }
        if !r.silent {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in if !r.silent { r.silent = true; self?.ended(r) } }
            return
        }
        // it says "quit" with 0. An error has a reason in its last line
        let status = r.process.terminationStatus
        if status == 0 || whenEnded != nil { fail(nil) } else { fail(r.errors.last ?? "It ended with the code \(status).") }
    }

    /// It runs no more: `why`, or nil if that was wanted.
    private func fail(_ why: String?) {
        run = nil
        asked = []
        if let a = awake { ProcessInfo.processInfo.endActivity(a); awake = nil }
        state = why.map { .failed($0) } ?? .off
        let done = whenEnded
        whenEnded = nil
        done?()
    }

    private func send(_ what: [String: Any]) {
        guard let d = try? JSONSerialization.data(withJSONObject: what) else { return }
        try? run?.into.fileHandleForWriting.write(contentsOf: d + Data([10]))
    }

    /// Words typed into the field, which has closed.
    func say(_ words: String) {
        holders.remove(.field)
        if ready { send(["say": words, "hold": !holders.isEmpty]) } else { asked.append(words); if !running { start(listen: false) } }
    }

    func listen(_ on: Bool) { quiet = !on; send(["listen": on]) }
    /// What it does ends, and what was typed before this isn't done any more.
    func stop() { asked = []; send(["stop": true]) }
    func newKey() { send(["key": true]) }
    func newKeyboard() { if ready { send(["keys": Keyboard.keys()]) } }
    func keepLog(_ on: Bool) { send(["log": on]) }

    /// While the person has this app's menu open, or types into its field, the agent keeps its hands off the mouse and the keyboard:
    /// a click would close them, and a letter would land in them.
    enum Holder { case menu, field }

    /// Its hands are still when this returns, or after a moment if it doesn't answer.
    func hold(for who: Holder) {
        let held = !holders.isEmpty
        holders.insert(who)
        guard ready, !held else { return }
        while stillNow.wait(timeout: .now()) == .success {}  // (of earlier ones)
        send(["hold": true])
        _ = stillNow.wait(timeout: .now() + 0.3)
    }

    func letGo(for who: Holder) {
        if holders.remove(who) != nil, holders.isEmpty { send(["hold": false]) }
    }

    /// Ends the agent. It goes by itself once its input is closed; if it doesn't, it is ended.
    func end(then: @escaping () -> Void = {}) {
        guard let r = run else { then(); return }
        whenEnded = then
        guard r.process.isRunning else { if !r.over { fail(nil) }; return }  // (not started yet; or it has just ended)
        try? r.into.fileHandleForWriting.close()
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { if r.process.isRunning { r.process.terminate() } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { if r.process.isRunning { kill(r.process.processIdentifier, SIGKILL) } }
    }
}

/// With "Keep a Log" on, what the agent prints goes into a file for each start, beside the folders with its pictures. Else nowhere.
enum Output {
    private static var file: FileHandle?

    static func next() {
        try? file?.close()
        file = nil
    }

    static func keep(_ line: String) {
        guard Settings.log else { next(); return }
        if file == nil {
            let day = DateFormatter(), all = FileManager.default
            day.locale = Locale(identifier: "en_US_POSIX")
            day.dateFormat = "yyyy-MM-dd_HH-mm-ss"
            try? all.createDirectory(at: Agent.logs, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            let old = ((try? all.contentsOfDirectory(atPath: Agent.logs.path)) ?? []).filter { $0.hasSuffix(".txt") }.sorted()
            for o in old.dropLast(19) { try? all.removeItem(at: Agent.logs.appendingPathComponent(o)) }  // as many as steplog.py keeps
            let f = Agent.logs.appendingPathComponent(day.string(from: Date()) + ".txt")
            guard all.createFile(atPath: f.path, contents: nil, attributes: [.posixPermissions: 0o600]) else { return }
            file = try? FileHandle(forWritingTo: f)
        }
        try? file?.write(contentsOf: Data((line + "\n").utf8))
    }
}

enum Settings {
    /// Whether the person has switched the microphone on. Only then does it go on by itself the next time.
    static var listen: Bool {
        get { UserDefaults.standard.bool(forKey: "listen") }
        set { UserDefaults.standard.set(newValue, forKey: "listen") }
    }
    /// The person has started it once. Before that it doesn't start by itself.
    static var started: Bool {
        get { UserDefaults.standard.bool(forKey: "started") }
        set { UserDefaults.standard.set(newValue, forKey: "started") }
    }
    static var log: Bool {
        get { UserDefaults.standard.bool(forKey: "log") }
        set { UserDefaults.standard.set(newValue, forKey: "log") }
    }
}
