import AVFoundation
import AppKit
import ApplicationServices

/// The three permissions, as macOS sees them now, and the way to each.
struct Access: Equatable, Codable {
    enum Kind: String, CaseIterable { case microphone, accessibility, screen }
    var microphone = false, accessibility = false, screen = false
    var partly = false  // accessibility, but only for some apps (macOS 27.3): clicks and keys don't get through then
    var needed: Bool { !accessibility || !screen }  // without the microphone one can still type

    subscript(kind: Kind) -> Bool {
        switch kind { case .microphone: microphone; case .accessibility: accessibility; case .screen: screen }
    }

    /// For a program asking for itself. An app that is running can be told an old answer, so the app asks through
    /// a new helper of its own (`now`), which gets the same permissions and the answer of this moment.
    static func here() -> Access {
        let trusted = AXIsProcessTrusted(), acts = !Control.chosen || CGPreflightPostEventAccess()
        return Access(microphone: AVCaptureDevice.authorizationStatus(for: .audio) == .authorized, accessibility: trusted && acts, screen: CGPreflightScreenCaptureAccess(),
                      partly: trusted && !acts)
    }

    static func now() -> Access {
        (try? JSONDecoder().decode(Access.self, from: Data(Tool.run(Bundle.main.executablePath!, ["--access"]).out.utf8))) ?? here()
    }

    /// Asks macOS to ask the person, and opens the place in System Settings where the answer is given. A permission that is missing
    /// may have been given to an earlier version: macOS goes by the signature, and the old entry, though switched on, counts for
    /// nothing and keeps macOS from asking. So this app's own entry is taken out first.
    static func ask(_ kind: Kind) {
        DispatchQueue.global(qos: .userInitiated).async {
            if let me = Bundle.main.bundleIdentifier, me.hasSuffix("open-skydive") {  // (without a name it would be every app's)
                let service = switch kind { case .microphone: "Microphone"; case .accessibility: "Accessibility"; case .screen: "ScreenCapture" }
                _ = Tool.run("/usr/bin/tccutil", ["reset", service, me])
            }
            DispatchQueue.main.async {
                switch kind {
                case .microphone:
                    let then = Date()
                    AVCaptureDevice.requestAccess(for: .audio) { yes in  // (a no that comes at once is an old one: macOS didn't ask)
                        if !yes, Date().timeIntervalSince(then) < 0.5 { DispatchQueue.main.async { openSettings(kind) } }
                    }
                    return
                case .accessibility: _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
                case .screen: _ = CGRequestScreenCaptureAccess()
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { openSettings(kind) }
            }
        }
    }

    static let switchOn = "Switch on Open Skydive in System Settings. It is noticed here by itself."

    static func openSettings(_ kind: Kind) {
        let pane = switch kind { case .microphone: "Privacy_Microphone"; case .accessibility: "Privacy_Accessibility"; case .screen: "Privacy_ScreenCapture" }
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?" + pane)!)
    }
}

/// The permission to use other apps. macOS has renamed it twice, and gives it in another way since 27.3.
enum Control {
    private static let v = ProcessInfo.processInfo.operatingSystemVersion
    static let chosen = v.majorVersion > 27 || v.majorVersion == 27 && v.minorVersion >= 3  // for some apps, or for all
    static let name = chosen ? "System & App Protection Override" : v.majorVersion == 27 ? "Device Control and Data Access" : "Accessibility"
    static let how = chosen ? "In Privacy & Security > System & App Protection Override press +, choose Open Skydive, then “Override System Protections”." : Access.switchOn
}

/// Small command-line programs that macOS has.
enum Tool {
    static func run(_ path: String, _ args: [String], input: String? = nil) -> (ok: Bool, out: String) {
        let p = Process(), out = Pipe(), into = Pipe()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        p.standardInput = input == nil ? FileHandle.nullDevice : into
        do { try p.run() } catch { return (false, "") }
        if let input { try? into.fileHandleForWriting.write(contentsOf: Data(input.utf8)); try? into.fileHandleForWriting.close() }
        let d = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return (p.terminationStatus == 0, String(decoding: d, as: UTF8.self))
    }
}

/// The OpenRouter key. It is kept in the Keychain, at the place where agent.py looks for it (decide.py), by the same tool.
enum Key {
    static let service = "openrouter-api-key", tool = "/usr/bin/security"
    enum Answer: Equatable { case works, unpaid, unknown, unchecked }

    static var stored: Bool { Tool.run(tool, ["find-generic-password", "-s", service]).ok }  // (doesn't read the key itself)
    static func looksRight(_ key: String) -> Bool { key.range(of: "^sk-or-[A-Za-z0-9_-]{14,200}$", options: .regularExpression) != nil }

    /// The key goes in through the tool's input: as an argument, every program on this Mac could see it.
    static func store(_ key: String) -> Bool {
        guard looksRight(key) else { return false }
        _ = Tool.run(tool, ["-i"], input: "add-generic-password -U -a \"\(NSUserName())\" -s \(service) -w \"\(key)\"\n")
        return Tool.run(tool, ["find-generic-password", "-s", service, "-w"]).out.trimmingCharacters(in: .newlines) == key
    }

    /// Asks OpenRouter whether it knows the key.
    static func check(_ key: String, then: @escaping (Answer) -> Void) {
        var r = URLRequest(url: URL(string: "https://openrouter.ai/api/v1/key")!, timeoutInterval: 8)
        r.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
        let session = URLSession(configuration: .ephemeral)
        session.dataTask(with: r) { data, response, _ in
            var a = Answer.unchecked
            switch (response as? HTTPURLResponse)?.statusCode {
            case 200: a = (((try? JSONSerialization.jsonObject(with: data ?? Data())) as? [String: Any])?["data"] as? [String: Any])?["is_free_tier"] as? Bool == true ? .unpaid : .works
            case 401, 403: a = .unknown
            default: break
            }
            DispatchQueue.main.async { then(a) }
        }.resume()
        session.finishTasksAndInvalidate()
    }
}
