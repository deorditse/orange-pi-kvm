from __future__ import annotations

import errno
from functools import wraps
import os
import struct
import threading
import time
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
            deadline = time.monotonic() + 0.025
            while True:
                try:
                    written = os.write(self._open(), report)
                    if written != len(report):
                        raise HIDUnavailable(f"Short HID write to {self.path}: {written}/{len(report)}")
                    return
                except OSError as exc:
                    remaining = deadline - time.monotonic()
                    if exc.errno in {errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR} and remaining > 0:
                        # HID reports are atomic: EAGAIN consumed no bytes. Never
                        # retry a short report or replay a partially sent motion.
                        time.sleep(min(0.001, remaining))
                        continue
                    if exc.errno in {errno.ENODEV, errno.EPIPE, errno.ESHUTDOWN}:
                        self.close()
                    raise HIDUnavailable(f"HID write failed for {self.path}: {exc}") from exc

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


def _serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


class Keyboard:
    def __init__(self, path: str) -> None:
        self._lock = threading.RLock()
        self.writer = HIDWriter(path)
        self.modifiers = 0
        self.keys: list[int] = []
        self._needs_release = False

    @property
    def available(self) -> bool:
        return self.writer.available

    @_serialized
    def report(self) -> bytes:
        keys = self.keys[:6] + [0] * (6 - len(self.keys[:6]))
        return bytes([self.modifiers, 0, *keys])

    @_serialized
    def event(self, code: str, down: bool) -> None:
        if self._needs_release:
            self.release_all()
        modifiers, keys = self.modifiers, list(self.keys)
        if code in MODIFIERS:
            bit = MODIFIERS[code]
            modifiers = modifiers | bit if down else modifiers & ~bit
        else:
            key = KEYCODES.get(code)
            if key is None:
                return
            if down and key not in keys and len(keys) < 6:
                keys.append(key)
            elif not down and key in keys:
                keys.remove(key)
        try:
            self.writer.write(bytes([modifiers, 0, *(keys + [0] * (6 - len(keys)))]))
        except HIDUnavailable:
            self._needs_release = True
            raise
        self.modifiers, self.keys = modifiers, keys

    @_serialized
    def release_all(self) -> None:
        self._needs_release = True
        self.writer.write(bytes(8))
        self.modifiers = 0
        self.keys.clear()
        self._needs_release = False

    @_serialized
    def ctrl_alt_delete(self) -> None:
        if self._needs_release:
            self.release_all()
        try:
            self.writer.write(bytes([0x05, 0, 0x4C, 0, 0, 0, 0, 0]))
            self.modifiers, self.keys = 0x05, [0x4C]
        finally:
            self.release_all()


class Mouse:
    def __init__(self, path: str) -> None:
        self._lock = threading.RLock()
        self.writer = HIDWriter(path)
        self.buttons = 0
        self._needs_release = False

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

    @_serialized
    def event(self, dx: int = 0, dy: int = 0, wheel: int = 0, buttons: int | None = None) -> None:
        if self._needs_release:
            self.release_all()
        next_buttons = self.buttons if buttons is None else buttons & 0xFF
        xs = self._chunks(int(dx))
        ys = self._chunks(int(dy))
        ws = self._chunks(int(wheel))
        count = max(len(xs), len(ys), len(ws))
        for i in range(count):
            x = xs[i] if i < len(xs) else 0
            y = ys[i] if i < len(ys) else 0
            w = ws[i] if i < len(ws) else 0
            try:
                self.writer.write(struct.pack("Bbbb", next_buttons, x, y, w))
            except HIDUnavailable:
                self._needs_release = True
                raise
            self.buttons = next_buttons

    @_serialized
    def release_all(self) -> None:
        self._needs_release = True
        self.writer.write(bytes(4))
        self.buttons = 0
        self._needs_release = False


class HIDController:
    def __init__(self, keyboard_path: str, mouse_path: str) -> None:
        self.keyboard = Keyboard(keyboard_path)
        self.mouse = Mouse(mouse_path)
        # One lock covers reports AND committed state across every lifecycle call.
        self._lock = self.keyboard._lock = self.mouse._lock = threading.RLock()

    @_serialized
    def release_all(self) -> None:
        errors: list[Exception] = []
        for device in (self.keyboard, self.mouse):
            try:
                device.release_all()
            except Exception as exc:  # best-effort cleanup on disconnect
                errors.append(exc)
        if errors:
            message = "Both HID devices failed to release" if len(errors) == 2 else "A HID device failed to release"
            raise HIDUnavailable(message) from errors[0]
