from __future__ import annotations

import errno
import os
import struct
import threading
from pathlib import Path


KEYCODES: dict[str, int] = {
    **{f"Key{chr(65 + i)}": 0x04 + i for i in range(26)},
    "Digit1": 0x1E,
    "Digit2": 0x1F,
    "Digit3": 0x20,
    "Digit4": 0x21,
    "Digit5": 0x22,
    "Digit6": 0x23,
    "Digit7": 0x24,
    "Digit8": 0x25,
    "Digit9": 0x26,
    "Digit0": 0x27,
    "Enter": 0x28,
    "Escape": 0x29,
    "Backspace": 0x2A,
    "Tab": 0x2B,
    "Space": 0x2C,
    "Minus": 0x2D,
    "Equal": 0x2E,
    "BracketLeft": 0x2F,
    "BracketRight": 0x30,
    "Backslash": 0x31,
    "Semicolon": 0x33,
    "Quote": 0x34,
    "Backquote": 0x35,
    "Comma": 0x36,
    "Period": 0x37,
    "Slash": 0x38,
    "CapsLock": 0x39,
    **{f"F{i}": 0x39 + i for i in range(1, 13)},
    "PrintScreen": 0x46,
    "ScrollLock": 0x47,
    "Pause": 0x48,
    "Insert": 0x49,
    "Home": 0x4A,
    "PageUp": 0x4B,
    "Delete": 0x4C,
    "End": 0x4D,
    "PageDown": 0x4E,
    "ArrowRight": 0x4F,
    "ArrowLeft": 0x50,
    "ArrowDown": 0x51,
    "ArrowUp": 0x52,
    "NumLock": 0x53,
    "NumpadDivide": 0x54,
    "NumpadMultiply": 0x55,
    "NumpadSubtract": 0x56,
    "NumpadAdd": 0x57,
    "NumpadEnter": 0x58,
    **{f"Numpad{i}": code for i, code in enumerate((0x62, 0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E, 0x5F, 0x60, 0x61))},
    "NumpadDecimal": 0x63,
    "ContextMenu": 0x65,
}

MODIFIERS: dict[str, int] = {
    "ControlLeft": 0x01,
    "ShiftLeft": 0x02,
    "AltLeft": 0x04,
    "MetaLeft": 0x08,
    "ControlRight": 0x10,
    "ShiftRight": 0x20,
    "AltRight": 0x40,
    "MetaRight": 0x80,
}


class HIDUnavailable(RuntimeError):
    pass


class HIDWriter:
    def __init__(self, path: str) -> None:
        self.path = path
        self._fd: int | None = None
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return Path(self.path).exists()

    def _open(self) -> int:
        if self._fd is None:
            try:
                self._fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as exc:
                raise HIDUnavailable(f"Cannot open {self.path}: {exc}") from exc
        return self._fd

    def write(self, report: bytes) -> None:
        with self._lock:
            try:
                written = os.write(self._open(), report)
                if written != len(report):
                    raise HIDUnavailable(f"Short HID write to {self.path}: {written}/{len(report)}")
            except OSError as exc:
                if exc.errno in {errno.ENODEV, errno.EPIPE, errno.ESHUTDOWN}:
                    self.close()
                raise HIDUnavailable(f"HID write failed for {self.path}: {exc}") from exc

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


class Keyboard:
    def __init__(self, path: str) -> None:
        self.writer = HIDWriter(path)
        self.modifiers = 0
        self.keys: list[int] = []

    @property
    def available(self) -> bool:
        return self.writer.available

    def report(self) -> bytes:
        keys = self.keys[:6] + [0] * (6 - len(self.keys[:6]))
        return bytes([self.modifiers, 0, *keys])

    def event(self, code: str, down: bool) -> None:
        if code in MODIFIERS:
            bit = MODIFIERS[code]
            self.modifiers = self.modifiers | bit if down else self.modifiers & ~bit
        else:
            key = KEYCODES.get(code)
            if key is None:
                return
            if down and key not in self.keys and len(self.keys) < 6:
                self.keys.append(key)
            elif not down and key in self.keys:
                self.keys.remove(key)
        self.writer.write(self.report())

    def release_all(self) -> None:
        self.modifiers = 0
        self.keys.clear()
        self.writer.write(self.report())

    def ctrl_alt_delete(self) -> None:
        self.writer.write(bytes([0x05, 0, 0x4C, 0, 0, 0, 0, 0]))
        self.writer.write(bytes(8))


class Mouse:
    def __init__(self, path: str) -> None:
        self.writer = HIDWriter(path)
        self.buttons = 0

    @property
    def available(self) -> bool:
        return self.writer.available

    @staticmethod
    def _chunks(value: int) -> list[int]:
        chunks: list[int] = []
        while value:
            chunk = max(-127, min(127, value))
            chunks.append(chunk)
            value -= chunk
        return chunks or [0]

    def event(self, dx: int = 0, dy: int = 0, wheel: int = 0, buttons: int | None = None) -> None:
        if buttons is not None:
            self.buttons = buttons & 0xFF
        xs = self._chunks(int(dx))
        ys = self._chunks(int(dy))
        ws = self._chunks(int(wheel))
        count = max(len(xs), len(ys), len(ws))
        for i in range(count):
            x = xs[i] if i < len(xs) else 0
            y = ys[i] if i < len(ys) else 0
            w = ws[i] if i < len(ws) else 0
            self.writer.write(struct.pack("Bbbb", self.buttons, x, y, w))

    def release_all(self) -> None:
        self.buttons = 0
        self.writer.write(bytes(4))


class HIDController:
    def __init__(self, keyboard_path: str, mouse_path: str) -> None:
        self.keyboard = Keyboard(keyboard_path)
        self.mouse = Mouse(mouse_path)

    def release_all(self) -> None:
        errors: list[Exception] = []
        for device in (self.keyboard, self.mouse):
            try:
                device.release_all()
            except Exception as exc:  # best-effort cleanup on disconnect
                errors.append(exc)
        if len(errors) == 2:
            raise HIDUnavailable("Both HID devices failed to release")
