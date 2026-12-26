"""macOS: Quartz event tap ile dinler, CGEvent ile uygular."""
import ctypes
import time

import objc
import Quartz as Q
from AppKit import NSPasteboard, NSPasteboardURLReadingFileURLsOnlyKey, NSURL
from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt

from keymap_mac import PC_TO_MAC

MARK = 0x4B4F5052      # kendi ürettiğimiz olayları tanımak için
# tuş kodu -> (cihaz biti, genel maske)
MODS = {59: (0x1, 0x40000), 62: (0x2000, 0x40000), 56: (0x2, 0x20000), 60: (0x4, 0x20000),
        55: (0x8, 0x100000), 54: (0x10, 0x100000), 58: (0x20, 0x80000), 61: (0x40, 0x80000)}
CAPS = 57
PX_PER_NOTCH = 50


def is_iso_keyboard():
    try:
        c = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        c.LMGetKbdType.restype = ctypes.c_uint8
        c.KBGetLayoutType.argtypes = [ctypes.c_int16]
        c.KBGetLayoutType.restype = ctypes.c_uint32
        return c.KBGetLayoutType(c.LMGetKbdType()) == int.from_bytes(b"ISO ", "big")
    except (OSError, AttributeError):
        return False


class Backend:
    name = "mac"

    def __init__(self):
        self.to_mac = dict(PC_TO_MAC)
        if is_iso_keyboard():
            self.to_mac[0x29], self.to_mac[0x56] = 10, 50
        self.to_pc = {v: k for k, v in self.to_mac.items()}
        self.src = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)
        self.held = set()                  # uygulanan modifier'lar
        self.pos = (0, 0)
        self.click = (None, 0, 0, 0, 0)    # tuş, zaman, x, y, sayı
        self.scroll_rest = [0.0, 0.0]

    @staticmethod
    def allowed(prompt=False):
        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: prompt}))

    def bounds(self):
        _, ids, _ = Q.CGGetActiveDisplayList(16, None, None)
        rs = [Q.CGDisplayBounds(i) for i in ids]
        return (int(min(r.origin.x for r in rs)), int(min(r.origin.y for r in rs)),
                int(max(r.origin.x + r.size.width for r in rs)),
                int(max(r.origin.y + r.size.height for r in rs)))

    def warp(self, x, y):
        Q.CGWarpMouseCursorPosition((x, y))
        Q.CGAssociateMouseAndMouseCursorPosition(True)     # warp sonrası gecikmeyi kaldırır

    def set_capture(self, on):
        Q.CGAssociateMouseAndMouseCursorPosition(not on)

    # --- pano
    def clip_seq(self):
        with objc.autorelease_pool():
            return NSPasteboard.generalPasteboard().changeCount()

    def clip_files(self):
        with objc.autorelease_pool():
            urls = NSPasteboard.generalPasteboard().readObjectsForClasses_options_(
                [NSURL], {NSPasteboardURLReadingFileURLsOnlyKey: True})
            return [str(u.path()) for u in urls or []]

    def clip_set_files(self, paths):
        with objc.autorelease_pool():
            pb = NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.writeObjects_([NSURL.fileURLWithPath_(p) for p in paths])

    # --- uygula
    def _post(self, ev):
        Q.CGEventSetIntegerValueField(ev, Q.kCGEventSourceUserData, MARK)
        flags = 0
        for k in self.held:
            flags |= MODS[k][0] | MODS[k][1]
        ev_flags = Q.CGEventGetFlags(ev) & ~0x1E207F       # modifier bitlerini biz yönetiyoruz
        Q.CGEventSetFlags(ev, ev_flags | flags)
        Q.CGEventPost(Q.kCGHIDEventTap, ev)

    def inject_move(self, x, y, button):
        dx, dy = x - self.pos[0], y - self.pos[1]
        self.pos = (x, y)
        kind = {None: Q.kCGEventMouseMoved, 0: Q.kCGEventLeftMouseDragged,
                1: Q.kCGEventRightMouseDragged}.get(button, Q.kCGEventOtherMouseDragged)
        ev = Q.CGEventCreateMouseEvent(self.src, kind, self.pos, button or 0)
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventDeltaX, dx)
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventDeltaY, dy)
        self._post(ev)

    def inject_button(self, n, down):
        if down:      # çift tıklama sayısını macOS bizden bekler
            b, t, x, y, c = self.click
            near = abs(x - self.pos[0]) < 5 and abs(y - self.pos[1]) < 5
            now = time.monotonic()
            c = c + 1 if b == n and near and now - t < 0.5 else 1
            self.click = (n, now, *self.pos, c)
        kinds = {0: (Q.kCGEventLeftMouseUp, Q.kCGEventLeftMouseDown),
                 1: (Q.kCGEventRightMouseUp, Q.kCGEventRightMouseDown)}
        kind = kinds.get(n, (Q.kCGEventOtherMouseUp, Q.kCGEventOtherMouseDown))[down]
        ev = Q.CGEventCreateMouseEvent(self.src, kind, self.pos, n)
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, self.click[4])
        self._post(ev)

    def inject_scroll(self, dx, dy):
        px = [round(v * PX_PER_NOTCH / 120) for v in (dy, -dx)]
        self._post(Q.CGEventCreateScrollWheelEvent(
            self.src, Q.kCGScrollEventUnitPixel, 2, px[0], px[1]))

    def inject_key(self, code, down):
        key = self.to_mac.get(code)
        if key is None:
            return
        if key in MODS:
            (self.held.add if down else self.held.discard)(key)
        self._post(Q.CGEventCreateKeyboardEvent(self.src, key, down))

    # --- dinle
    def run(self, core):
        def tap_cb(_proxy, kind, ev, _ref):
            if kind in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
                Q.CGEventTapEnable(self.tap, True)
                return ev
            if Q.CGEventGetIntegerValueField(ev, Q.kCGEventSourceUserData) == MARK:
                return ev
            return None if self._event(core, kind, ev) else ev

        kinds = [Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDragged, Q.kCGEventRightMouseDragged,
                 Q.kCGEventOtherMouseDragged, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp,
                 Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGEventOtherMouseDown,
                 Q.kCGEventOtherMouseUp, Q.kCGEventScrollWheel, Q.kCGEventKeyDown,
                 Q.kCGEventKeyUp, Q.kCGEventFlagsChanged]
        mask = 0
        for kd in kinds:
            mask |= 1 << kd
        self._cb = tap_cb
        self.tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap,
                                      Q.kCGEventTapOptionDefault, mask, tap_cb, None)
        if not self.tap:
            raise PermissionError("Klavye ve mouse dinlenemedi. Giriş İzleme iznini de ver.")
        source = Q.CFMachPortCreateRunLoopSource(None, self.tap, 0)
        Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), source, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(self.tap, True)
        while True:
            Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 0.2, False)

    def _event(self, core, kind, ev):
        field = lambda f: Q.CGEventGetIntegerValueField(ev, f)
        if kind in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDragged,
                    Q.kCGEventRightMouseDragged, Q.kCGEventOtherMouseDragged):
            p = Q.CGEventGetLocation(ev)
            return core.on_move(field(Q.kCGMouseEventDeltaX), field(Q.kCGMouseEventDeltaY), p.x, p.y)
        if kind in (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            return core.on_button(0, kind == Q.kCGEventLeftMouseDown)
        if kind in (Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp):
            return core.on_button(1, kind == Q.kCGEventRightMouseDown)
        if kind in (Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp):
            return core.on_button(field(Q.kCGMouseEventButtonNumber), kind == Q.kCGEventOtherMouseDown)
        if kind == Q.kCGEventScrollWheel:
            if field(Q.kCGScrollWheelEventIsContinuous):       # trackpad: piksel
                raw = [field(Q.kCGScrollWheelEventPointDeltaAxis2) * -120 / PX_PER_NOTCH,
                       field(Q.kCGScrollWheelEventPointDeltaAxis1) * 120 / PX_PER_NOTCH]
            else:
                raw = [field(Q.kCGScrollWheelEventDeltaAxis2) * -120,
                       field(Q.kCGScrollWheelEventDeltaAxis1) * 120]
            out = []
            for i, v in enumerate(raw):
                v += self.scroll_rest[i]
                out.append(int(v))
                self.scroll_rest[i] = v - int(v)
            return core.on_scroll(*out)
        key = field(Q.kCGKeyboardEventKeycode)
        code = self.to_pc.get(key)
        if code is None:
            return core.capturing
        if kind == Q.kCGEventFlagsChanged:
            if key == CAPS:            # caps her basışta tek olay üretir
                return core.on_key(code, True) | core.on_key(code, False)
            if key not in MODS:
                return core.capturing
            return core.on_key(code, bool(Q.CGEventGetFlags(ev) & MODS[key][0]))
        return core.on_key(code, kind == Q.kCGEventKeyDown)
