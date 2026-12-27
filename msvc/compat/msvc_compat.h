// Force-included (/FI) into every Riffle translation unit when building with MSVC.
// Maps the GCC builtins and attributes the sources use to MSVC equivalents. No solver logic lives here.
#pragma once
#if !defined(_MSC_VER) || defined(__clang__)
#error "msvc_compat.h is only for cl.exe"
#endif

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <immintrin.h>
#include <intrin.h>
#include <malloc.h>
#include <time.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <type_traits>

// noinline / always_inline / target / may_alias: optimisation hints, or permissions cl.exe always grants
// (it accepts any intrinsic in any function and does no type-based alias analysis).
#define __attribute__(...)

// The solver checks the CPU at run time only under this macro (solver.cpp). GCC defines it on x86-64.
#ifndef __x86_64__
#define __x86_64__ 1
#endif

inline int __builtin_popcount(unsigned x) { return static_cast<int>(__popcnt(x)); }
inline int __builtin_popcountll(unsigned long long x) { return static_cast<int>(__popcnt64(x)); }
// As in GCC, the result for 0 is undefined; no caller passes 0.
inline int __builtin_ctz(unsigned x) { return static_cast<int>(_tzcnt_u32(x)); }
inline int __builtin_ctzll(unsigned long long x) { return static_cast<int>(_tzcnt_u64(x)); }
inline float __builtin_fmaf(float a, float b, float c) {
  return _mm_cvtss_f32(_mm_fmadd_ss(_mm_set_ss(a), _mm_set_ss(b), _mm_set_ss(c)));
}

// F16C scalar conversions (macros: the rounding mode must be a literal).
#define _cvtss_sh(x, mode) static_cast<uint16_t>(_mm_extract_epi16(_mm_cvtps_ph(_mm_set_ss(x), mode), 0))
inline float _cvtsh_ss(uint16_t x) { return _mm_cvtss_f32(_mm_cvtph_ps(_mm_cvtsi32_si128(x))); }

inline int riffle_cpu_supports(const char* name) {
  int leaf1[4], leaf7[4];
  __cpuidex(leaf1, 1, 0);
  __cpuidex(leaf7, 7, 0);
  const bool os_avx = (leaf1[2] >> 27 & 1) && (_xgetbv(0) & 6) == 6;
  if (!std::strcmp(name, "avx2")) return os_avx && (leaf7[1] >> 5 & 1);
  if (!std::strcmp(name, "fma")) return os_avx && (leaf1[2] >> 12 & 1);
  if (!std::strcmp(name, "f16c")) return os_avx && (leaf1[2] >> 29 & 1);
  std::abort();  // an unknown feature name must not be answered with a guess
}
#define __builtin_cpu_supports(name) riffle_cpu_supports(name)

// GCC's `float __attribute__((vector_size(16)))`, as used by four_payoffs: element-wise + - *, brace
// initialisation from four floats, zero initialisation and indexing.
struct RiffleFloat4 {
  __m128 v;
  RiffleFloat4() = default;  // as in GCC: `Row x[N];` is left uninitialised, `Row x{};` is zero
  RiffleFloat4(__m128 x) : v(x) {}
  RiffleFloat4(float a, float b, float c, float d) : v(_mm_setr_ps(a, b, c, d)) {}
  float operator[](int i) const {
    alignas(16) float x[4];
    _mm_store_ps(x, v);
    return x[i];
  }
  __forceinline RiffleFloat4& operator+=(const RiffleFloat4& o) { v = _mm_add_ps(v, o.v); return *this; }
};
__forceinline RiffleFloat4 operator+(const RiffleFloat4& a, const RiffleFloat4& b) { return _mm_add_ps(a.v, b.v); }
__forceinline RiffleFloat4 operator-(const RiffleFloat4& a, const RiffleFloat4& b) { return _mm_sub_ps(a.v, b.v); }
__forceinline RiffleFloat4 operator*(const RiffleFloat4& a, const RiffleFloat4& b) { return _mm_mul_ps(a.v, b.v); }

// R315 also uses pairs of doubles and of floats, with writable elements and vector-scalar products, and eight
// unaligned floats laid over an array.
template <class T>
struct RifflePair {
  T x[2];
  __forceinline T& operator[](int i) { return x[i]; }
  __forceinline const T& operator[](int i) const { return x[i]; }
  __forceinline RifflePair& operator+=(const RifflePair& o) { x[0] += o.x[0]; x[1] += o.x[1]; return *this; }
  friend __forceinline RifflePair operator+(const RifflePair& a, const RifflePair& b) { return {a.x[0] + b.x[0], a.x[1] + b.x[1]}; }
  friend __forceinline RifflePair operator-(const RifflePair& a, const RifflePair& b) { return {a.x[0] - b.x[0], a.x[1] - b.x[1]}; }
  friend __forceinline RifflePair operator*(const RifflePair& a, const RifflePair& b) { return {a.x[0] * b.x[0], a.x[1] * b.x[1]}; }
  friend __forceinline RifflePair operator*(const RifflePair& a, T b) { return {a.x[0] * b, a.x[1] * b}; }
  friend __forceinline RifflePair operator*(T a, const RifflePair& b) { return {a * b.x[0], a * b.x[1]}; }
};
using RiffleDouble2 = RifflePair<double>;
using RiffleFloat2 = RifflePair<float>;
template <class To, class From>
__forceinline To riffle_convert(const From& v) {
  using T = std::remove_reference_t<decltype(To{}.x[0])>;
  return {static_cast<T>(v.x[0]), static_cast<T>(v.x[1])};
}
#define __builtin_convertvector(value, type) riffle_convert<type>(value)

struct RiffleFloat8u {
  float x[8];
  __forceinline RiffleFloat8u& operator+=(__m256 o) { _mm256_storeu_ps(x, _mm256_add_ps(_mm256_loadu_ps(x), o)); return *this; }
};
__forceinline __m256 operator*(float a, const RiffleFloat8u& b) { return _mm256_mul_ps(_mm256_set1_ps(a), _mm256_loadu_ps(b.x)); }

// GCC allows arithmetic on __m256 itself, and a scalar operand applies to every lane. R315 uses these forms.
__forceinline __m256 operator+(__m256 a, __m256 b) { return _mm256_add_ps(a, b); }
__forceinline __m256 operator-(__m256 a, __m256 b) { return _mm256_sub_ps(a, b); }
__forceinline __m256 operator*(__m256 a, __m256 b) { return _mm256_mul_ps(a, b); }
__forceinline __m256 operator*(__m256 a, float b) { return _mm256_mul_ps(a, _mm256_set1_ps(b)); }
__forceinline __m256& operator+=(__m256& a, __m256 b) { return a = _mm256_add_ps(a, b); }
__forceinline __m256& operator-=(__m256& a, __m256 b) { return a = _mm256_sub_ps(a, b); }

// GCC defines these for -march=haswell; cl.exe has only __AVX2__ for the same set. R315 selects its AVX2 code by them.
#if defined(__AVX2__) && !defined(__FMA__)
#define __FMA__ 1
#define __F16C__ 1
#endif

// In LLVM's OpenMP runtime (libomp.lib) but missing from Microsoft's omp.h.
extern "C" int __cdecl omp_get_num_places(void);
extern "C" int __cdecl omp_get_place_num_procs(int);

// clock_gettime for the two CPU clocks the sources read (timing reports only). Defined in msvc_compat.cpp so that
// windows.h is not pulled into every file.
#ifndef CLOCK_PROCESS_CPUTIME_ID
#define CLOCK_PROCESS_CPUTIME_ID 2
#define CLOCK_THREAD_CPUTIME_ID 3
#endif
int clock_gettime(int clock, struct timespec* ts);
