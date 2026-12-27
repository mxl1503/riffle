// Linked into every Riffle program built with MSVC.
#include <windows.h>

int clock_gettime(int clock, struct timespec* ts) {
  FILETIME made, ended, kernel, user;
  const BOOL ok = clock == CLOCK_THREAD_CPUTIME_ID
                      ? GetThreadTimes(GetCurrentThread(), &made, &ended, &kernel, &user)
                      : GetProcessTimes(GetCurrentProcess(), &made, &ended, &kernel, &user);
  if (!ok) return -1;
  auto ticks = [](const FILETIME& t) { return (static_cast<unsigned long long>(t.dwHighDateTime) << 32) + t.dwLowDateTime; };
  const unsigned long long total = ticks(kernel) + ticks(user);  // 100 ns units
  ts->tv_sec = static_cast<time_t>(total / 10000000);
  ts->tv_nsec = static_cast<long>(total % 10000000 * 100);
  return 0;
}

// Upstream links with a 16 MB stack, which libgomp's workers inherit. LLVM's runtime gives workers its own default
// instead, so ask for the same 16 MB before the first parallel region.
extern "C" void __cdecl kmp_set_stacksize_s(size_t bytes);
static const int worker_stack = (kmp_set_stacksize_s(16777216), 0);
