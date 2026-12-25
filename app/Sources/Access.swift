import AVFoundation
import AppKit
import ApplicationServices

/// The three permissions, as macOS sees them now, and the way to each.
struct Access: Equatable, Codable {
    enum Kind: String, CaseIterable { case microphone, accessibility, screen }
    var microphone = false, accessibility = false, screen = false
    var needed: Bool { !accessibility || !screen }  // without the microphone one can still type

    subscript(kind: Kind) -> Bool {
        switch kind { case .microphone: microphone; case .accessibility: accessibility; case .screen: screen }
    }

    /// For a program asking for itself. An app that is running can be told an old answer, so the app asks through
    /// a new helper of its own (`now`), which gets the same permissions and the answer of this moment.
    static func here() -> Access {
        Access(microphone: AVCaptureDevice.authorizationStatus(for: .audio) == .authorized, accessibility: AXIsProcessTrusted(), screen: CGPreflightScreenCaptureAccess())
    }

    static func now(_ then: @escaping (Access) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let out = Tool.run(Bundle.main.executablePath!, ["--access"]).out
            let a = (try? JSONDecoder().decode(Access.self, from: Data(out.utf8))) ?? here()
            DispatchQueue.main.async { then(a) }
        }
    }

    /// Asks macOS to ask the person. macOS asks only once; after that only System Settings helps.
    static func ask(_ kind: Kind) {
        switch kind {
        case .microphone:
            if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined { AVCaptureDevice.requestAccess(for: .audio) { _ in } } else { openSettings(kind) }
        case .accessibility:
            _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
        case .screen:
            if !CGRequestScreenCaptureAccess() { openSettings(kind) }
        }
    }

    static func openSettings(_ kind: Kind) {
        let pane = switch kind { case .microphone: "Privacy_Microphone"; case .accessibility: "Privacy_Accessibility"; case .screen: "Privacy_ScreenCapture" }
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?" + pane)!)
    }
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
    static func looksRight(_ key: String) -> Bool { key.range(of: "^[A-Za-z0-9_-]{20,200}$", options: .regularExpression) != nil }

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
