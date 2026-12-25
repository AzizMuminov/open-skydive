import Carbon
import Foundation

/// Which key gives which character with the keyboard layout that is chosen now. The agent sends shortcuts as keys, by their places on
/// a U.S. keyboard: with a French layout its ⌘A would arrive as ⌘Q.
enum Keyboard {
    static let changed = Notification.Name(kTISNotifySelectedKeyboardInputSourceChanged as String)

    /// The characters are those that macOS reads while ⌘ is down: with a Russian or a Greek layout these are the Latin ones.
    static func keys(of layout: String? = nil) -> [String: Int] {
        let source = layout.map { (TISCreateInputSourceList([kTISPropertyInputSourceID as String: $0] as CFDictionary, true)?.takeRetainedValue() as? [TISInputSource])?.first }
            ?? TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue()
        guard let source, let p = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData) else { return [:] }
        let table = UnsafeRawPointer(CFDataGetBytePtr(Unmanaged<CFData>.fromOpaque(p).takeUnretainedValue())!).assumingMemoryBound(to: UCKeyboardLayout.self)
        var found: [String: Int] = [:]
        for code in 0...50 {
            var dead: UInt32 = 0, n = 0, c = [UniChar](repeating: 0, count: 4)
            guard UCKeyTranslate(table, UInt16(code), UInt16(kUCKeyActionDown), UInt32(cmdKey >> 8), UInt32(LMGetKbdType()), OptionBits(kUCKeyTranslateNoDeadKeysMask),
                                 &dead, c.count, &n, &c) == noErr, n == 1, (0x21...0x7E).contains(c[0]) else { continue }
            let key = String(UnicodeScalar(UInt8(c[0]))).lowercased()
            if found[key] == nil { found[key] = code }
        }
        withExtendedLifetime(source) {}
        return found
    }
}
