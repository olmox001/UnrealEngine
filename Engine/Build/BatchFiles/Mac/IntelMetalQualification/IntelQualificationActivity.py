"""Scoped macOS scheduling for the isolated, unattended qualification editor.

Match FMacPlatformApplicationMisc::PostInit's use of NSProcessInfo during
cook, but allow idle display and system sleep. No power settings, bundle
defaults or scheduler policies are modified. Only the current process is
eligible. The owner ends the activity on the last tick, even on failure.
"""
import atexit
import ctypes
import os
import platform
import threading
from pathlib import Path


class EditorActivity:
    def __init__(self):
        if platform.system() != "Darwin" or platform.machine() != "x86_64":
            raise RuntimeError("Only the Intel Mac qualification host is supported")
        self._pid = os.getpid()
        self._thread = threading.get_ident()
        self._foundation = ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
        self._objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        self._objc.objc_getClass.restype = ctypes.c_void_p
        self._objc.objc_getClass.argtypes = [ctypes.c_char_p]
        self._objc.sel_registerName.restype = ctypes.c_void_p
        self._objc.sel_registerName.argtypes = [ctypes.c_char_p]
        ptr = ctypes.c_void_p
        # The editor's embedded Python lacks PyObjC. Give objc_msgSend the
        # exact return/argument types of each public Foundation method.
        klass = self._objc.objc_getClass
        info = self._send(ptr, klass(b"NSProcessInfo"), b"processInfo")
        text = self._send(ptr, klass(b"NSString"), b"stringWithUTF8String:",
                          (ctypes.c_char_p,), (b"Intel Metal offscreen qualification",))
        if not info or not text:
            raise RuntimeError("NSProcessInfo setup failed")
        # NSProcessInfo.h: NSActivityUserInitiatedAllowingIdleSystemSleep.
        options = 0x00FFFFFF & ~(1 << 20)
        token = self._send(ptr, info, b"beginActivityWithOptions:reason:",
                           (ctypes.c_uint64, ptr), (options, text))
        if not token:
            raise RuntimeError("beginActivityWithOptions failed")
        self._info = info
        self._token = self._send(ptr, token, b"retain")
        atexit.register(self.close)

    def _send(self, result, receiver, selector, signature=(), arguments=()):
        proto = ctypes.CFUNCTYPE(result, ctypes.c_void_p, ctypes.c_void_p, *signature)
        method = proto(("objc_msgSend", self._objc))
        return method(receiver, self._objc.sel_registerName(selector), *arguments)

    def close(self):
        if not self._token or self._pid != os.getpid():
            return
        if self._thread != threading.get_ident():
            raise RuntimeError("End the qualification activity on its owning thread")
        token, self._token = self._token, None
        self._send(None, self._info, b"endActivity:", (ctypes.c_void_p,), (token,))
        self._send(None, token, b"release")
        atexit.unregister(self.close)


def begin(project, command_line):
    name = Path(project).name
    if name not in ("NaniteGate", "MetaHumanGroomGate", "InlineRTQualification"):
        raise RuntimeError("Not a qualification fixture")
    flags = set(command_line.lower().split())
    if not {"-unattended", "-renderoffscreen", "-metaloffscreenonly"} <= flags:
        raise RuntimeError("Activity is limited to unattended offscreen runs")
    return EditorActivity()
