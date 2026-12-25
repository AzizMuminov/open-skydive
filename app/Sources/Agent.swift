import Foundation

/// The agent: the Python program in this app, started as its helper, so macOS counts what it does as done by Open Skydive.
/// How the two talk is described in link.py.
final class Agent: ObservableObject {
    enum State: Equatable {
        case off                // not running
        case loading, listening, muted, hearing, working, waiting
        case failed(String)     // it ended by itself: why
    }

    @Published private(set) var state = State.off
    @Published private(set) var said = ""       // what it heard last
    @Published private(set) var tells = ""      // what it said last, on the screen
    private var process: Process?
    private var input: FileHandle?
    private var errors: [String] = []           // the last lines that are no message to the app
    private var asked: [String] = []            // typed while it was still loading
    private var awake: NSObjectProtocol?        // macOS slows down apps that show no window

    var running: Bool { process?.isRunning ?? false }
    var ready: Bool { running && state != .loading }
    var listens: Bool { running && state != .muted && !quiet }
    private var quiet = false                   // started, or switched, with the microphone off

    static let resources = Bundle.main.resourceURL!
    static let data = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Open Skydive")
    static var logs: URL { data.appendingPathComponent("logs") }

    func start(listen: Bool) {
        guard !running else { self.listen(listen); return }
        let p = Process(), into = Pipe(), out = Pipe(), err = Pipe(), here = Agent.resources
        p.executableURL = here.appendingPathComponent("python/bin/python3.13")
        // -E -s: only what is in the app counts, whatever Python settings this Mac has. -B: never write into the app
        p.arguments = ["-E", "-s", "-B", "-u", "-X", "utf8", "-W", "ignore", here.appendingPathComponent("agent/agent.py").path, "--app", listen ? "listen" : "off"]
        p.currentDirectoryURL = here
        p.environment = environment()
        p.standardInput = into
        p.standardOutput = out
        p.standardError = err
        errors = []
        quiet = !listen
        state = .loading
        read(err) { [weak self] in self?.hear($0) }
        read(out) { Agent.keep($0) }
        p.terminationHandler = { [weak self] p in DispatchQueue.main.async { self?.ended(p) } }
        awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "It listens and works for its user")
        do { try p.run() } catch {
            state = .failed("It couldn't be started: \(error.localizedDescription)")
            return
        }
        process = p
        input = into.fileHandleForWriting
    }

    private func environment() -> [String: String] {
        let mine = ProcessInfo.processInfo.environment
        var e = mine.filter { ["HOME", "USER", "LOGNAME", "TMPDIR", "__CF_USER_TEXT_ENCODING"].contains($0.key) }
        e["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        e["LANG"] = "en_US.UTF-8"
        e["PYTHONDONTWRITEBYTECODE"] = "1"  // for the program it starts itself, which draws the pointer
        e["WHISPER_MODEL"] = Agent.resources.appendingPathComponent("whisper-base").path
        e["HF_HUB_OFFLINE"] = "1"
        e["SKYDIVE_RECIPES"] = Agent.data.appendingPathComponent("my_recipes").path
        e["SKYDIVE_MEMORY"] = Agent.data.appendingPathComponent("my_memory").path
        e["SKYDIVE_LOGS"] = Agent.logs.path
        e["AGENT_LOG"] = Settings.log ? "1" : "0"
        return e
    }

    /// Calls `each` with every whole line that comes, on the main thread.
    private func read(_ pipe: Pipe, each: @escaping (String) -> Void) {
        var rest = Data()
        pipe.fileHandleForReading.readabilityHandler = { h in
            let more = h.availableData
            if more.isEmpty { h.readabilityHandler = nil }  // the other end is closed
            rest.append(more)
            var lines: [String] = []
            while let n = rest.firstIndex(of: 10) {
                lines.append(String(decoding: rest[rest.startIndex..<n], as: UTF8.self))
                rest.removeSubrange(rest.startIndex...n)
            }
            if more.isEmpty, !rest.isEmpty { lines.append(String(decoding: rest, as: UTF8.self)); rest = Data() }
            if !lines.isEmpty { DispatchQueue.main.async { lines.forEach(each) } }
        }
    }

    private func hear(_ line: String) {
        guard line.hasPrefix("\u{1e}"), let d = try? JSONSerialization.jsonObject(with: Data(line.dropFirst().utf8)) as? [String: Any] else {
            if !line.trimmingCharacters(in: .whitespaces).isEmpty { errors = Array((errors + [line]).suffix(12)); Agent.keep(line) }
            return
        }
        if let s = d["said"] as? String { said = s }
        if let s = d["tells"] as? String { tells = s }
        if let s = d["trouble"] as? String { tells = s }
        switch d["state"] as? String {
        case "loading": state = .loading
        case "listening": state = .listening; quiet = false
        case "off": state = .muted; quiet = true
        case "hearing": state = .hearing
        case "working": state = .working
        case "waiting": state = .waiting
        default: break
        }
        if ready, !asked.isEmpty { asked.forEach { send(["say": $0]) }; asked = [] }
    }

    private func ended(_ p: Process) {
        guard p === process else { return }
        process = nil
        input = nil
        asked = []
        if let a = awake { ProcessInfo.processInfo.endActivity(a); awake = nil }
        // it says "quit" with 0. An error has a reason in its last line
        state = p.terminationStatus == 0 || leaving ? .off : .failed(errors.last ?? "It ended with the code \(p.terminationStatus).")
        let done = whenEnded
        whenEnded = nil
        leaving = false
        done?()
    }

    private func send(_ what: [String: Any]) {
        guard let d = try? JSONSerialization.data(withJSONObject: what) else { return }
        try? input?.write(contentsOf: d + Data([10]))
    }

    func say(_ words: String) {
        if ready { send(["say": words]) } else { asked.append(words); if !running { start(listen: false) } }
    }

    func listen(_ on: Bool) { quiet = !on; send(["listen": on]) }
    func stop() { send(["stop": true]) }

    private var leaving = false
    private var whenEnded: (() -> Void)?

    /// Ends the agent. It goes by itself once its input is closed; if it doesn't, it is ended.
    func end(then: @escaping () -> Void = {}) {
        guard let p = process, p.isRunning else { then(); return }
        leaving = true
        whenEnded = then
        try? input?.close()
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { if p.isRunning { p.terminate() } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { if p.isRunning { kill(p.processIdentifier, SIGKILL) } }
    }

    /// With "Keep a Log" on, what it prints goes into a file beside its pictures. Else it goes nowhere.
    private static func keep(_ line: String) {
        guard Settings.log else { return }
        let file = logs.appendingPathComponent("output.txt")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        if !FileManager.default.fileExists(atPath: file.path) { FileManager.default.createFile(atPath: file.path, contents: nil, attributes: [.posixPermissions: 0o600]) }
        guard let h = try? FileHandle(forWritingTo: file) else { return }
        _ = try? h.seekToEnd()
        try? h.write(contentsOf: Data((line + "\n").utf8))
        try? h.close()
    }
}

enum Settings {
    /// Whether the microphone was on when it was used last.
    static var listen: Bool {
        get { UserDefaults.standard.object(forKey: "listen") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "listen") }
    }
    static var log: Bool {
        get { UserDefaults.standard.bool(forKey: "log") }
        set { UserDefaults.standard.set(newValue, forKey: "log") }
    }
}
