# Sets CXX, and on macOS SDKROOT where it is needed. The build scripts read this file; it is not run by itself.
if test -z "${CXX:-}"; then
    CXX=g++
    if test "$(uname -s)" = Darwin; then
        # Apple's g++ is clang without OpenMP. Homebrew installs GCC as g++-NN: take the newest.
        for v in 20 19 18 17 16 15 14 13 12 11; do
            if command -v "g++-$v" >/dev/null; then CXX=g++-$v; break; fi
        done
    elif command -v g++-16 >/dev/null; then CXX=g++-16; fi
fi
export CXX
if test "$(uname -s)" = Darwin; then
    if ! echo 'int main() {}' | "$CXX" -x c++ -fopenmp -fsyntax-only - 2>/dev/null; then
        echo "$CXX has no OpenMP. Install GCC with: brew install gcc" >&2
        exit 1
    fi
    # A GCC that was built on an older macOS looks for that version's SDK. Point it at the installed one.
    if test -z "${SDKROOT:-}" && ! echo '#include <cstdio>' | "$CXX" -x c++ -fsyntax-only - 2>/dev/null; then
        SDKROOT=$(xcrun --show-sdk-path)
        export SDKROOT
    fi
fi
