# Building Riffle with MSVC

**Upstream supports only GCC (MinGW on Windows), not MSVC.** From the repository root:

    python msvc/install.py FOLDER          # copies the current commit into a new FOLDER and builds it there

FOLDER then holds `src/`, the build and the launcher `serve.py`. Run the commands below inside it.

    python build.py                    # clean build of everything, about 65 s; log in build.log
    python build.py core flop wide     # the same without R315 (see "Which flops have EV")
    python serve.py --serve PORT       # the service on 127.0.0.1:PORT
    python prove.py river flop wide r315   # solves over HTTP on a random free port

Use Python 3.12 or later with numpy. A rebuild deletes `src/solver/build`, so stop the server first.

## Changes to the C++

`build.py` never edits `src/solver/src` or `src/app`. It patches the generated copy in `src/solver/build` and
stops if a patch with an expected count does not match. `build-info.json` lists each one with its reason.

| Change | Why it means the same |
|---|---|
| `compat/msvc_compat.h`, included in every file | GCC bit builtins, `__builtin_fmaf`, `_cvtss_sh`/`_cvtsh_ss` and `__builtin_cpu_supports` become the matching instructions or a CPUID check. `__attribute__` becomes nothing: the uses are inlining and target hints, or aliasing and alignment permissions that MSVC does not need. |
| `clock_gettime`, `kmp_set_stacksize_s` in `compat/msvc_compat.cpp` | The clock is used for CPU timing reports. The other call gives OpenMP workers the 16 MB stack that upstream's link flag gives them. |
| `vector_size` types become small structs | Same element-wise `+ - *`. `Row x[N]` stays uninitialised and `Row x{}` is zero, as in GCC. |
| `#pragma omp simd reduction(...)` removed | MSVC ignores the clause. The loops now run in source order, which is the strict form of the same sum or maximum. |
| `std::free` becomes `_aligned_free` in the flop solvers | Upstream's own Windows step (`solver/build.sh`). |
| R315: `__builtin_assoc_barrier(x)` becomes `(x)` | `/fp:precise` does not fuse or reorder rounded operations. |
| R315: the option parser's `else if` chain is cut in two | MSVC allows 128 nested blocks. The same option still reaches the same branch. |
| R315: `loop(no_vector)` on five four-element loops | MSVC 14.44 crashes while vectorising them. |
| App locks, progress and per-decision flop EV | Upstream's own awk programs, read from `app/engine/build.sh` and run by Git's awk. |

`/fp:precise` never fuses a multiply and an add, while GCC does by default. Results can therefore differ from an
upstream build in the last digits, and after many iterations by more than that in decisions that are close to
indifferent. No upstream binary was available to compare with.

Warning C4556 (immediate 8 for `_mm256_cvtps_ph`) is harmless: 4 million random vectors gave the same bits as with 0.

## Changes around the Python

`serve.py` uses upstream's `server.app.Handler` and scripts unedited. The launcher adds:

- `pylib/resource.py` for the Unix-only `resource` module. It loads upstream's `solver/windows_usage.py`.
- A Windows job object, so ending the server also ends a running solve.
- No console windows for solver programs, as in the packaged app.
- An exclusive port: a second server on the same port fails.
- A wrapper around `solver.execute` that drops the server's cached copy of a solve before solving it again. The server
  keeps `policy.bin` memory-mapped and Windows does not delete an open file, so `fresh: true` on a spot already shown
  failed with `WinError 183`. This is in upstream's Python, not in this build.

## What works

All four engines: river and turn, exact narrow flops, sampled wide flops with EV and flop locks, and R315.
Turn, river and flop locks hold, and the judge runs.

Upstream's test suite, unmodified (18 tests): 15 pass, 1 fails (`test_progress`), 2 error (`test_report`,
`test_wide_single_raised`). All three stop on the `WinError 183` above, because the tests hold a solve open while
solving it again. `test_report` passes when run alone, and with `policy.bin` read into memory
(`diag_tests.py`, run from `src/app`) all 18 pass. Upstream runs these tests on Linux only.

These results are from before the EV helpers used several threads and the cache had a size limit. The MSVC build has not
been run since, and the 7 tests that came with those changes have not been run on it.

## Known limits

- **Which flops have EV.** With R315 built, wide unopened flops with stacks of at least 8 pots go to it and show no EV
  or accuracy, as upstream. Without it they go to the sampled solver, which gives EV.
- **Speed.** The narrow flop in `prove.py` does about 6 to 8 iterations a second on 4 threads. A 5 s budget leaves
  8 to 16% exploitability there. 300 iterations reached 0.12%, in 60 s on an earlier, slower build whose output was
  bit-identical over 20 iterations. Give narrow flops an iteration
  count or a longer budget, and check the accuracy figure.
- **Timed solves vary.** A time budget gives a different iteration count each run. Use `iterations` for repeatable results.
- **OpenMP runtime.** The programs load `libomp140.x86_64.dll` from `C:\Windows\System32`, where the Visual Studio
  tools put it. They will not start on a computer without it. Microsoft does not license that DLL for redistribution.
- **CPU.** AVX2, FMA and F16C are required.
- **2 GB seeks.** The offline `blend=` option of the flop solvers seeks with a 32-bit `long` on Windows. The app does not use it.
- `nlhe_node`, `nlhe_protect` and the `ev63` build compile and link, but no proof here exercises them. The app never
  runs them.
