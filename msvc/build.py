"""Build Riffle's solver programs on Windows with MSVC, from the source copy in ./src that install.py made.

    python build.py                 everything (core, flop, wide, r315)
    python build.py core flop       only these stages, in this order (later stages use earlier ones)

It follows solver/build.sh, app/engine/build.sh and app/engine/r315.py step by step. Upstream supports MinGW GCC only,
so the generated copy in src/solver/build gets the small source patches listed in PATCHES and every file is compiled
with compat/msvc_compat.h. The awk programs that add the app's locks and progress are read out of app/engine/build.sh
itself. Commands and compiler output go to build.log, results to build-info.json.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
SOLVER = SRC / "solver"
ENGINE = SRC / "app/engine"
BUILD = SOLVER / "build"
COMPAT = HERE / "compat"
LOG = HERE / "build.log"
INFO = HERE / "build-info.json"
VCVARS = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat")
AWK = Path(r"C:\Program Files\Git\usr\bin\awk.exe")
JOBS = int(os.getenv("JOBS", "6"))
STAGES = ("core", "flop", "wide", "r315")

FLAGS = ["/nologo", "/c", "/O2", "/Ob3", "/arch:AVX2", "/fp:precise", "/std:c++17", "/openmp:llvm", "/openmp:experimental", "/EHsc", "/bigobj",
         "/Zc:preprocessor", "/Zc:__cplusplus", "/Zc:lambda", "/utf-8", "/MT", "/W1", "/wd4068"]
LINK = ["/STACK:16777216", "psapi.lib", "libomp.lib"]

# (files under build/, old text or regular expression, new text, expected count per file or None for any, why it means the same)
PATCHES = [
    ("**/*.cpp", re.compile(r"^#pragma omp simd reduction\(.*$", re.M), "// msvc: simd reduction pragma removed", None,
     "cl.exe parses but ignores reduction clauses on simd loops. Without the pragma the loop runs in source order, "
     "which is the meaning the reduction clause relaxes for speed."),
    ("**/*.h", re.compile(r"^#pragma omp simd reduction\(.*$", re.M), "// msvc: simd reduction pragma removed", None,
     "As above."),
    ("*/nlhe/fullcfr/*.cpp", "using Row = float __attribute__((vector_size(16)));", "using Row = RiffleFloat4;", None,
     "GCC vector extension. RiffleFloat4 (compat/msvc_compat.h) is four floats with the same element-wise + - *."),
    ("r315/nlhe/fullcfr/fullcfr.cpp", re.compile(r"=double __attribute__\(\(vector_size\(16\)\)\);"), "=RiffleDouble2;", 3,
     "GCC vector extension: two doubles, element-wise."),
    ("r315/nlhe/fullcfr/fullcfr.cpp", "=float __attribute__((vector_size(8)));", "=RiffleFloat2;", 2,
     "GCC vector extension: two floats, element-wise."),
    ("r315/nlhe/fullcfr/allin.h", "float __attribute__((vector_size(4*lanes), aligned(4), may_alias));", "RiffleFloat8u;", 1,
     "GCC vector extension: eight unaligned floats (lanes is 8 with AVX2). The product is rounded before the sum, as written."),
    ("r315/nlhe/fullcfr/fullcfr.cpp", "__has_builtin(__builtin_assoc_barrier)", "1", None,
     "cl.exe has no __has_builtin. The barrier forbids fusing or reordering a rounded product; /fp:precise never does that."),
    ("r315/nlhe/fullcfr/fullcfr.cpp", "__builtin_assoc_barrier(", "(", None, "As above: the parentheses are enough under /fp:precise."),
    ("r315/nlhe/fullcfr/fullcfr.cpp", '\n      else if (k == "pay115") ',
     '\n      else goto riffle_more_options;\n      continue;\n      riffle_more_options:\n      if (k == "pay115") ', 1,
     "cl.exe allows 128 nested blocks and this option parser is one longer else-if chain. The chain is cut in two: an option "
     "matched in the first half goes on to the next argument, as before, and any other is tried against the second half."),
    ("r315/nlhe/fullcfr/fullcfr.cpp", "for(int j=0;j<4;++j)if(eligible>>j&1)",
     "__pragma(loop(no_vector)) for(int j=0;j<4;++j)if(eligible>>j&1)", 5,
     "cl.exe 14.44 crashes (C1001) while vectorising these four-element loops. The hint only keeps them scalar."),
]


def log(text):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n")


def environment():
    out = subprocess.run(f'cmd /s /c ""{VCVARS}" >nul && set"', capture_output=True, text=True, check=True).stdout
    env = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    for name in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(name, None)
    return env


ENV = None
KEEP_GOING = bool(os.getenv("KEEP_GOING"))   # report every failing file instead of stopping at the first


def tool(name):
    return shutil.which(name, path=next(v for k, v in ENV.items() if k.upper() == "PATH"))


def run(command, cwd, tries=1):
    start = time.perf_counter()
    done = subprocess.run([str(x) for x in command], cwd=cwd, env=ENV, capture_output=True, text=True, errors="replace")
    log(f"\n[{cwd}]\n{subprocess.list2cmdline([str(x) for x in command])}\n{done.stdout}{done.stderr}"
        f"-> exit {done.returncode}, {time.perf_counter() - start:.1f} s")
    if done.returncode and "LNK1104" in done.stdout and tries < 6:
        time.sleep(2)   # the virus scanner can hold a program that was just written
        return run(command, cwd, tries + 1)
    if done.returncode and KEEP_GOING:
        lines = [x for x in (done.stdout + done.stderr).splitlines() if "error" in x.lower()]
        print("FAILED", Path(command[-1]).name, *lines[:12], sep="\n  ", flush=True)
    elif done.returncode:
        lines = [x for x in (done.stdout + done.stderr).splitlines() if "error" in x.lower()]
        raise SystemExit(f"Failed: {Path(command[-1]).name}\n" + "\n".join(lines[:40]) + f"\nSee {LOG}")


def compile_(source, obj, includes, cwd):
    obj.parent.mkdir(parents=True, exist_ok=True)
    run([tool("cl.exe"), *FLAGS, *(f"/I{i}" for i in includes), f"/FI{COMPAT / 'msvc_compat.h'}", f"/Fo{obj}", source], cwd)
    return obj


def link(objects, stem):
    """Write stem.exe, and the same program as stem: some scripts look for it without .exe (as app/desktop/build.py)."""
    exe = stem.with_name(stem.name + ".exe")
    exe.parent.mkdir(parents=True, exist_ok=True)
    run([tool("link.exe"), "/nologo", "/INCREMENTAL:NO", f"/OUT:{exe}", *LINK, *objects, COMPAT_OBJ], exe.parent)
    shutil.copy2(exe, stem)
    print("built", exe.relative_to(HERE), flush=True)


COMPAT_OBJ = HERE / "obj/msvc_compat.obj"


def patch():
    """Apply PATCHES to the generated tree. A patch that does not match exactly stops the build."""
    for pattern, old, new, count, _ in PATCHES:
        files = sorted(BUILD.glob(pattern))
        if not files:
            raise SystemExit(f"No file matches {pattern}")
        for path in files:
            text = path.read_bytes().decode()
            pattern_ = re.compile(re.escape(old)) if isinstance(old, str) else old
            text, found = pattern_.subn(lambda m: new, text)
            if count is not None and found != count:
                raise SystemExit(f"{path}: expected {count} of {old!r}, found {found}")
            if found:
                path.write_bytes(text.encode())


def awk_programs():
    """The two awk programs with bodies (flop EV + locks, river/turn locks) and the progress one, from build.sh."""
    text = lf(ENGINE / "build.sh").decode()
    programs = re.findall(r"awk ((?:-v \w+=\"\$\w+\" ?)+)(?:\\\n\s*)?'(.*?)'", text, re.S)
    if len(programs) != 3:
        raise SystemExit("app/engine/build.sh changed: expected three awk programs")
    return [p for _, p in programs]


def lf(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def shell_value(name, nth=0):
    """A single-quoted assignment in app/engine/build.sh."""
    found = re.findall(rf"^\s*{name}='([^'\n]*)'$", lf(ENGINE / "build.sh").decode(), re.M)
    return found[nth]


def awk(program, values, source, target):
    script = HERE / "obj" / (target.stem + "." + hashlib.sha256(program.encode()).hexdigest()[:8] + ".awk")
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_bytes(program.encode())
    before = source.read_bytes()
    for value in values.values():
        if value.encode() not in before:
            raise SystemExit(f"{source} changed: {value!r} is missing")
    command = [str(AWK), *(x for k, v in values.items() for x in ("-v", f"{k}={v}")), "-f", script.as_posix(), source.as_posix()]
    done = subprocess.run(command, capture_output=True, check=True)
    log(f"\n{subprocess.list2cmdline(command)} > {target}")
    after = done.stdout
    if after.count(b"\n") <= before.count(b"\n"):
        raise SystemExit(f"awk added nothing to {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(after)


COMMON = "handeval tree solver dl net equity eqmatrix product fullgame bucket_river_leaf build_rev".split()
NODE = "lrebel flop_dl v1_generator turn_expand flop_expand nlhe_node".split()


def core():
    """solver/build.sh up to the turn and river solver, the app's helpers, and the river/turn solver with locks."""
    if BUILD.exists():
        shutil.rmtree(BUILD)   # fails, on purpose, while a server or a shell still uses it
    shutil.copytree(SOLVER / "src", BUILD)
    # The checkout this was copied from may have CRLF line ends. Work on the bytes that are in the commit.
    for path in [*BUILD.rglob("*.cpp"), *BUILD.rglob("*.h")]:
        path.write_bytes(lf(path))
    # solver/build.sh does this on Windows: aligned memory has its own release call there.
    for path in BUILD.glob("*/nlhe/fullcfr/*.cpp"):
        path.write_bytes(path.read_bytes().replace(b"std::free(", b"_aligned_free("))
    patch()
    compile_(COMPAT / "msvc_compat.cpp", COMPAT_OBJ, [], HERE)
    cpp = BUILD / "nlhe/cpp"
    out = cpp / "build"
    includes = [SOLVER / "win", BUILD, cpp]
    units = sorted((p for p in cpp.glob("*.cpp")), key=lambda p: -p.stat().st_size)
    with ThreadPoolExecutor(JOBS) as pool:
        list(pool.map(lambda p: compile_(p, out / f"{p.stem}.obj", includes, cpp), units))
    objs = lambda names: [out / f"{n}.obj" for n in names]
    link(objs([*COMMON, "sl", "v1_generator", "sl_main"]), out / "nlhe_sl")
    link(objs([*COMMON, "sl", "v1_generator", "main"]), out / "nlhe_solve")
    link(objs([*COMMON, "tree_stats"]), out / "tree_stats")
    link(objs([*COMMON, *NODE]), out / "nlhe_node")
    link(objs(["protect27", *COMMON, "sl", "v1_generator"]), out / "nlhe_protect")
    # Upstream links fast30/nlhe/cpp to nlhe/cpp. A copy needs no symlink rights.
    shutil.copytree(cpp, BUILD / "fast30/nlhe/cpp")

    for name in ("equity_tool", "ev_tool"):
        obj = compile_(ENGINE / f"{name}.cpp", HERE / f"obj/{name}.obj", [SOLVER / "win", cpp], ENGINE)
        link([obj, *objs(["equity", "handeval"])], ENGINE / "build" / name)

    # app-lock: main.cpp with the app's locks and progress, everything else as built above.
    dest = BUILD / "app-lock/nlhe/cpp"
    awk(awk_programs()[2], dict(line="Solver solver(tree, ranges, prm);", step="    done += step;"),
        cpp / "main.cpp", dest / "app_main.cpp")
    obj = compile_(dest / "app_main.cpp", HERE / "obj/app_main.obj", [SOLVER / "win", cpp, ENGINE], dest)
    link([obj, *objs([*COMMON, "sl", "v1_generator"])], dest / "build/nlhe_solve")
    for name in ("nlhe_sl", "tree_stats", "nlhe_node", "nlhe_protect"):
        for suffix in ("", ".exe"):
            shutil.copy2(out / (name + suffix), dest / "build" / (name + suffix))


def flop():
    """The exact flop solver: the research build and the app's copy with progress."""
    cpp = BUILD / "nlhe/cpp"
    objs = [cpp / f"build/{n}.obj" for n in ("eqmatrix", "handeval", "tree")]
    fast = BUILD / "fast30/nlhe/fullcfr"
    lock = BUILD / "app-lock/nlhe/fullcfr"
    lock.mkdir(parents=True, exist_ok=True)
    for h in [*fast.glob("*.h"), ENGINE / "progress.h"]:
        shutil.copy2(h, lock / h.name)
    awk(awk_programs()[1], dict(tick=shell_value("tick")), fast / "runouts.cpp", lock / "runouts.cpp")

    def one(folder):
        obj = compile_(folder / "runouts.cpp", folder / "build/runouts.obj", [SOLVER / "win", BUILD, cpp], folder)
        link([obj, *objs], folder / "build/fullcfr")
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(one, (fast, lock)))


def wide():
    """The sampled flop solver, the one with the EV pass, and the app's copy of that with flop locks."""
    cpp = BUILD / "menu57/nlhe/cpp"
    shared = [BUILD / f"nlhe/cpp/build/{n}.obj" for n in ("eqmatrix", "handeval")]
    includes = [SOLVER / "win", BUILD, cpp]
    tree = compile_(cpp / "tree.cpp", cpp / "build/tree.obj", includes, cpp)
    ev, app = BUILD / "ev63/nlhe/fullcfr", BUILD / "app-ev/nlhe/fullcfr"
    app.mkdir(parents=True, exist_ok=True)
    for h in [*ev.glob("*.h"), ENGINE / "locks.h", ENGINE / "progress.h"]:
        shutil.copy2(h, app / h.name)
    awk(awk_programs()[0], dict(mark=shell_value("mark"), line=shell_value("line"), tick=shell_value("tick")),
        ev / "fullcfr.cpp", app / "fullcfr.cpp")

    def one(job):
        folder, name = job
        obj = compile_(folder / f"{name}.cpp", folder / f"build/{name}.obj", includes, folder)
        link([obj, tree, *shared], folder / "build/fullcfr")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, ((BUILD / "menu57/nlhe/fullcfr", "guarded"), (ev, "guarded"), (app, "fullcfr"))))


def r315():
    """app/engine/r315.py with cl.exe."""
    src = BUILD / "r315/nlhe"
    path = src / "fullcfr/fullcfr.cpp"
    text, tick = path.read_bytes(), b"      if (o.time_s > 0 && now_s() - t0 >= o.time_s) break;"
    if b'#include "progress.h"' not in text:
        if text.count(tick) != 1 or text.count(b"_aligned_free(") != 4:
            raise SystemExit("R315 changed; compare with app/engine/r315.py")
        path.write_bytes(b'#include "progress.h"\n' + text.replace(tick, b"      app_progress(it);\n" + tick))
    shutil.copy2(ENGINE / "progress.h", path.parent)
    units = [path, *(src / f"cpp/{n}.cpp" for n in ("eqmatrix", "handeval", "tree"))]
    includes = [src / "cpp", SOLVER / "win"]
    with ThreadPoolExecutor(4) as pool:
        objs = list(pool.map(lambda p: compile_(p, src / f"fullcfr/build/{p.stem}.obj", includes, src.parent), units))
    link(objs, src / "fullcfr/build/fullcfr")


def info(stages, wall):
    version = subprocess.run([tool("cl.exe")], env=ENV, capture_output=True, text=True).stderr.splitlines()[0]
    binaries = {}
    for exe in sorted([*BUILD.rglob("*.exe"), *(ENGINE / "build").glob("*.exe")]):
        binaries[exe.relative_to(HERE).as_posix()] = hashlib.sha256(exe.read_bytes()).hexdigest()
    # PokerLab identifies a build by this file, so it also has to change with the Python that serves the solver.
    server = {p.name: hashlib.sha256(lf(p)).hexdigest() for p in sorted((SRC / "app/server").glob("*.py"))}
    patches = [
        dict(files="every file", old="GCC builtins, attributes and vector operators", new="compat/msvc_compat.h and msvc_compat.cpp",
             why="Portability shims with the same results. See NOTES.md."),
        dict(files="*/nlhe/fullcfr/*.cpp", old="std::free(", new="_aligned_free(", why="Upstream's own Windows step in solver/build.sh."),
        dict(files="app-lock main.cpp and runouts.cpp, app-ev fullcfr.cpp, r315 fullcfr.cpp", old="", new="app locks, progress and flop EV",
             why="Upstream's own edits: the awk programs in app/engine/build.sh, and app/engine/r315.py."),
    ]
    patches += [dict(files=f, old=o if isinstance(o, str) else f"regex: {o.pattern}", new=n, why=w) for f, o, n, _, w in PATCHES]
    INFO.write_text(json.dumps(dict(
        source_commit=(HERE / "commit.txt").read_text().strip(), server=server, compiler=version, flags=" ".join([*FLAGS, "/FI compat/msvc_compat.h", "/link", *LINK]),
        patches=patches, binaries=binaries, upstream_supported=False, stages=list(stages), build_wall_s=round(wall, 1)), indent=1) + "\n")


def main():
    global ENV
    stages = sys.argv[1:] or list(STAGES)
    if set(stages) - set(STAGES):
        raise SystemExit(__doc__)
    LOG.write_text(f"build.py {' '.join(stages)}\n")
    ENV = environment()
    start = time.perf_counter()
    for name in stages:
        t = time.perf_counter()
        globals()[name]()
        print(f"{name}: {time.perf_counter() - t:.0f} s", flush=True)
    info(stages, time.perf_counter() - start)


if __name__ == "__main__":
    main()
