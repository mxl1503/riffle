#!/bin/sh
# Builds the solver programs the app uses from solver/src into solver/build. Needs g++ with OpenMP (GCC 11 or later).
# RESEARCH=1 also builds the programs that only the research scripts (solver/*.py) use.
set -eu
cd "$(dirname "$0")"
research=${RESEARCH:-}
jobs=${JOBS:-$( (nproc || sysctl -n hw.ncpu) 2>/dev/null || echo 4)}
case "$(uname -m):$(uname -s)" in
    arm64:Darwin) arch=-mcpu=apple-m1; arm=1 ;;
    aarch64:*|arm64:*) arch=-mcpu=native; arm=1 ;;
    *) arch=-march=native; arm= ;;
esac
# SOLVER_ARCH overrides the CPU the programs are built for (downloads use -march=x86-64-v3: any AVX2 computer).
arch=${SOLVER_ARCH:-$arch}
. ./compiler.sh
cc=$CXX
flags="-O3 $arch -fno-trapping-math -std=c++17 -fopenmp -fPIC"
# Windows (MSYS2 UCRT64): win/sys stands in for the POSIX headers, the programs need no DLLs, and the stack is 16 MB.
win=
libs=
case "$(uname -s)" in MINGW*|MSYS*) win=1; flags="$flags -I$(pwd)/win"; libs="-static -Wl,--stack,16777216 -lpsapi" ;; esac

rm -rf build
mkdir build
cp -R src/. build/
root=$(pwd)/build
if test -n "$win"; then
    # Aligned memory comes from _aligned_malloc there (win/sys/mman.h) and has its own release call.
    for f in build/*/nlhe/fullcfr/*.cpp; do
        sed 's/std::free(/_aligned_free(/g' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
    done
fi
if test -n "$arm"; then
    # The sources use x86 vector intrinsics; on ARM they are translated by SIMDe (MIT licence).
    tar -xzf vendor/simde-71fd833d9666.tar.gz -C build
    mv build/simde-71fd833d9666141edcd1d3c109a80e228303d8d7/simde build/simde
    rm -rf build/simde-71fd833d9666141edcd1d3c109a80e228303d8d7
fi

# Objects of the turn and river solver, and the shared hand evaluation and tree code.
common="handeval tree solver dl net equity eqmatrix product fullgame bucket_river_leaf build_rev"
node="lrebel flop_dl v1_generator turn_expand flop_expand nlhe_node"
units="solver net sl equity bucket_river_leaf dl fullgame product handeval tree eqmatrix build_rev v1_generator main sl_main tree_stats"
flops="fast30/nlhe/fullcfr/runouts menu57/nlhe/fullcfr/guarded"
if test -n "$research"; then
    units="$units protect27 lrebel flop_dl turn_expand flop_expand nlhe_node"
    flops="$flops ev63/nlhe/fullcfr/guarded"
fi
cd "$root"
mkdir nlhe/cpp/build menu57/nlhe/cpp/build
# Compile everything at once. Each line is a source, its object and the folder of the headers it shares. The flop
# solvers take longest, so they go first.
export cc flags
{
    for f in $flops; do
        mkdir "${f%/*}/build"
        case "$f" in fast30/*) shared=nlhe/cpp ;; *) shared=menu57/nlhe/cpp ;; esac
        echo "$f.cpp ${f%/*}/build/${f##*/}.o $shared"
    done
    for o in $units; do echo "nlhe/cpp/$o.cpp nlhe/cpp/build/$o.o nlhe/cpp"; done
    echo "menu57/nlhe/cpp/tree.cpp menu57/nlhe/cpp/build/tree.o menu57/nlhe/cpp"
} | xargs -P "$jobs" -n 3 sh -c '"$cc" $flags -I. -I"$3" -c "$1" -o "$2"' sh

cd "$root/nlhe/cpp"
objs() { for o in "$@"; do printf 'build/%s.o ' "$o"; done; }
"$cc" $flags $(objs $common sl v1_generator main) -o build/nlhe_solve $libs
"$cc" $flags $(objs $common sl v1_generator sl_main) -o build/nlhe_sl $libs
"$cc" $flags $(objs $common tree_stats) -o build/tree_stats $libs
if test -n "$research"; then
    "$cc" $flags $(objs $common $node) -o build/nlhe_node $libs
    "$cc" $flags -o build/nlhe_protect build/protect27.o $(objs $common sl v1_generator) $libs
fi

# Flop solver on exact tables. On Windows ln makes a copy, so this comes after the links above.
cd "$root/fast30/nlhe"
ln -s ../../nlhe/cpp cpp
"$cc" $flags -o fullcfr/build/fullcfr fullcfr/build/runouts.o cpp/build/eqmatrix.o cpp/build/handeval.o cpp/build/tree.o $libs

# Flop solver that samples later streets. The app's build of the one with the EV pass is made by app/engine/build.sh.
cd "$root"
cp nlhe/cpp/build/eqmatrix.o nlhe/cpp/build/handeval.o menu57/nlhe/cpp/build/
for f in $flops; do
    case "$f" in fast30/*) continue ;; esac
    "$cc" $flags -o "${f%/*}/build/fullcfr" "${f%/*}/build/guarded.o" menu57/nlhe/cpp/build/eqmatrix.o \
        menu57/nlhe/cpp/build/handeval.o menu57/nlhe/cpp/build/tree.o $libs
done
