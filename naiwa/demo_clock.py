# SPDX-License-Identifier: Apache-2.0
"""One interruptible wait per synthetic player. No change to OS timer resolution."""

from __future__ import annotations

import ctypes as c
import os
import threading
import time


class PlaybackClock:
    """Single reader. The endpoint serializes wake/close and closes after the reader stops."""

    def __init__(self):
        self._handles = None
        self._event = threading.Event() if os.name != "nt" else None
        if self._event is not None:
            return
        from ctypes import wintypes as w

        api = c.WinDLL("kernel32", use_last_error=True)

        def bind(name, result, *args):
            function = getattr(api, name)
            function.argtypes, function.restype = args, result
            return function

        create = bind("CreateWaitableTimerExW", w.HANDLE, c.c_void_p, w.LPCWSTR, w.DWORD, w.DWORD)
        event = bind("CreateEventW", w.HANDLE, c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
        self._release = bind("CloseHandle", w.BOOL, w.HANDLE)
        self._signal = bind("SetEvent", w.BOOL, w.HANDLE)
        self._arm = bind(
            "SetWaitableTimer",
            w.BOOL,
            w.HANDLE,
            c.POINTER(c.c_int64),
            w.LONG,
            c.c_void_p,
            c.c_void_p,
            w.BOOL,
        )
        self._wait = bind(
            "WaitForMultipleObjects", w.DWORD, w.DWORD, c.POINTER(w.HANDLE), w.BOOL, w.DWORD
        )
        # CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, SYNCHRONIZE | TIMER_MODIFY_STATE.
        timer = create(None, None, 2, 0x100002)
        if not timer:
            return
        signal = event(None, False, False, None)
        if signal:
            self._handles = (w.HANDLE * 2)(timer, signal)
        else:
            self._release(timer)

    def wait(self, ns):
        if self._event is not None:
            self._event.wait(ns / 1_000_000_000)
            self._event.clear()
            return
        if self._handles is not None:
            # Negative 100 ns ticks request a relative, one-shot deadline.
            due = c.c_int64(-max(1, ns // 100))
            if self._arm(self._handles[0], c.byref(due), 0, None, None, False):
                if self._wait(2, self._handles, False, 0xFFFFFFFF) in (0, 1):
                    return
        # Unsupported timer or transient API failure. Retain normal file pacing.
        time.sleep(ns / 1_000_000_000)

    def wake(self):
        if self._event is not None:
            self._event.set()
        elif self._handles is not None:
            self._signal(self._handles[1])

    def close(self):
        if self._handles is not None:
            for handle in self._handles:
                self._release(handle)
            self._handles = None
