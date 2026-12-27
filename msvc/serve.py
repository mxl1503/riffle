"""Serve the locally built Riffle on 127.0.0.1, like the packaged app's `Riffle --serve PORT`.

    python serve.py --serve PORT

SOLVER_DATA_DIR (default ./data) and SOLVER_THREADS (default 4) are read from the environment. The HTTP handler and
every solver script are upstream's own files in ./src. The interpreter needs numpy.
"""
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
APP = HERE / "src/app"
ENGINE = HERE / "src/solver"


def contain():
    """Put this process in a job object that Windows closes with it, so that terminating the server also ends any
    solve it started."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not job or not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        print("Warning: could not create a job object; stopping the server may leave a running solve behind.", file=sys.stderr)
    # The handle stays open on purpose until the process ends.


def quiet():
    """As app/desktop/main.py: solver programs must not open console windows of their own."""
    import subprocess
    start = subprocess.Popen.__init__

    def hidden(self, *args, **kwargs):
        kwargs.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
        start(self, *args, **kwargs)
    subprocess.Popen.__init__ = hidden


def environment():
    os.environ["SOLVER_ENGINE_DIR"] = str(ENGINE)
    os.environ.setdefault("SOLVER_DATA_DIR", str(HERE / "data"))
    os.environ.setdefault("SOLVER_THREADS", "4")
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONPATH"] = os.pathsep.join(x for x in (str(HERE / "pylib"), os.environ.get("PYTHONPATH")) if x)
    sys.path.insert(0, str(APP))


def release_before_solving(app, solver):
    """The server keeps shown solves open (policy.bin is memory-mapped), and Windows does not delete an open file, so
    solving a shown spot again with "fresh" would fail. Drop the server's cached copy first; upstream drops it after
    the solve anyway."""
    import shutil
    import time
    execute = solver.execute

    def released(target, *args, **kwargs):
        with app.LOADED_LOCK:
            app.LOADED.pop(target.name, None)
        for _ in range(40):  # another request may still be reading it
            if not target.exists():
                break
            shutil.rmtree(target, ignore_errors=True)
            if target.exists():
                time.sleep(0.05)
        return execute(target, *args, **kwargs)
    solver.execute = released


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "--serve" or not sys.argv[2].isdigit():
        raise SystemExit(__doc__)
    environment()
    contain()
    quiet()
    from http.server import ThreadingHTTPServer
    from server import app, config, solver
    release_before_solving(app, solver)

    for needed in (config.ENGINE / "build/fast30/nlhe/fullcfr/build/fullcfr.exe", config.EQUITY_TOOL, config.EV_TOOL):
        if not needed.is_file():
            raise SystemExit(f"Missing {needed}. Run build.py first.")

    class Server(ThreadingHTTPServer):
        # On Windows SO_REUSEADDR would let two servers share one port.
        allow_reuse_address = False

    config.DATA.mkdir(parents=True, exist_ok=True)
    server = Server(("127.0.0.1", int(sys.argv[2])), app.Handler)
    print(f"Riffle (local MSVC build) on http://127.0.0.1:{sys.argv[2]} ({config.THREADS} threads), data in {config.DATA}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
