import AppKit
import SwiftUI

/// Draws the window in its states into files, without showing anything on the screen: to look at them after a change.
func pictures(into folder: String) {
    _ = NSApplication.shared
    try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
    func draw(_ name: String, dark: Bool, _ change: (Setup) -> Void) {
        let agent = Agent(), setup = Setup(agent: agent)
        change(setup)
        let v = NSHostingView(rootView: SetupView(setup: setup, agent: agent).background(Color(nsColor: .windowBackgroundColor)))
        let w = NSWindow(contentRect: .zero, styleMask: [.titled], backing: .buffered, defer: false)
        w.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        w.contentView = v
        w.setContentSize(v.fittingSize)
        v.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        guard let r = v.bitmapImageRepForCachingDisplay(in: v.bounds) else { return }
        v.cacheDisplay(in: v.bounds, to: r)
        try? r.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: "\(folder)/\(name).png"))
    }
    draw("first", dark: false) { _ in }
    draw("wrong key", dark: true) { $0.key = "sk-or-v1-abc"; $0.note = "OpenRouter doesn't know this key."; $0.access.microphone = true; $0.asked = [.accessibility] }
    draw("ready", dark: true) { $0.hasKey = true; $0.access = Access(microphone: true, accessibility: true, screen: true) }
    draw("typing only", dark: false) { $0.hasKey = true; $0.access = Access(microphone: false, accessibility: true, screen: true) }
    draw("some apps only", dark: false) { $0.hasKey = true; $0.access = Access(microphone: true, accessibility: false, screen: true, partly: true) }
    for (n, look) in [("plain", Pointer.Look.plain), ("hollow", .hollow), ("gold", .gold)] {
        let r = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 144, pixelsHigh: 144, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: r)
        Pointer.image(18, look).draw(in: NSRect(x: 0, y: 0, width: 144, height: 144))
        NSGraphicsContext.restoreGraphicsState()
        try? r.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: "\(folder)/pointer \(n).png"))
    }
}
