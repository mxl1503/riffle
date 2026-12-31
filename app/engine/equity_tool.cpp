// Check-down equity of both ranges on a 3, 4 or 5 card board.
// stdin: 2 x 1326 float32 reaches. stdout: 2 x 1326 float32 equities in [0, 1].
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <utility>
#include <vector>

#include "binary_io.h"
#include "cards.h"
#include "equity.h"

namespace {
using namespace nlhe;

// One complete board, as in solver/src/nlhe/cpp/equity.cpp: add to each hand the opponent mass it beats plus half the
// mass it ties (num) and all the mass it can meet (den).
void sweep(const std::vector<std::pair<uint32_t, int>>& sorted, const float* ro, std::vector<double>& num,
           std::vector<double>& den) {
  const auto& H = hands();
  const int m = static_cast<int>(sorted.size());
  double tot = 0, cs[kNumCards] = {0};
  for (int k = 0; k < m; ++k) {
    const int h = sorted[k].second;
    tot += ro[h];
    cs[H.cards[h][0]] += ro[h];
    cs[H.cards[h][1]] += ro[h];
  }
  double lt = 0, lcs[kNumCards] = {0};
  for (int i = 0; i < m;) {
    int j = i;
    while (j < m && sorted[j].first == sorted[i].first) ++j;
    double g = 0, gcs[kNumCards] = {0};
    for (int k = i; k < j; ++k) {
      const int h = sorted[k].second;
      g += ro[h];
      gcs[H.cards[h][0]] += ro[h];
      gcs[H.cards[h][1]] += ro[h];
    }
    for (int k = i; k < j; ++k) {
      const int h = sorted[k].second;
      const int a = H.cards[h][0], b = H.cards[h][1];
      const double below = lt - lcs[a] - lcs[b];
      const double tie = g - gcs[a] - gcs[b] + ro[h];
      const double all = tot - cs[a] - cs[b] + ro[h];
      num[h] += below + 0.5 * tie;
      den[h] += all;
    }
    for (int k = i; k < j; ++k) {
      const int h = sorted[k].second;
      lt += ro[h];
      lcs[H.cards[h][0]] += ro[h];
      lcs[H.cards[h][1]] += ro[h];
    }
    i = j;
  }
}

// The flop case of nlhe::checkdown_equity with one task per turn card. Partial sums are added in card order, so the
// result does not depend on the thread count.
void flop_equity(const std::vector<int>& board, const float* r0, const float* r1, float* out0, float* out1) {
  const auto& H = hands();
  const uint64_t bm = card_mask(board);
  struct Part { std::array<std::vector<double>, 2> num, den; };
  std::vector<Part> parts(52);
#pragma omp parallel for schedule(dynamic, 1)
  for (int x = 0; x < 52; ++x) {
    if (bm >> x & 1) continue;
    Part& q = parts[x];
    for (int p = 0; p < 2; ++p) q.num[p].assign(kNumHands, 0.0), q.den[p].assign(kNumHands, 0.0);
    std::vector<float> ro0(kNumHands), ro1(kNumHands);
    std::vector<std::pair<uint32_t, int>> sorted;
    int seven[7] = {board[0], board[1], board[2], x};
    for (int y = x + 1; y < 52; ++y) {
      if (bm >> y & 1) continue;
      const uint64_t m = bm | 1ull << x | 1ull << y;
      seven[4] = y;
      sorted.clear();
      std::fill(ro0.begin(), ro0.end(), 0.f);
      std::fill(ro1.begin(), ro1.end(), 0.f);
      for (int h = 0; h < kNumHands; ++h) {
        const int a = H.cards[h][0], b = H.cards[h][1];
        if ((m >> a & 1) || (m >> b & 1)) continue;
        seven[5] = a, seven[6] = b;
        sorted.push_back({eval7(seven, 7), h});
        ro0[h] = r0[h], ro1[h] = r1[h];
      }
      std::sort(sorted.begin(), sorted.end());
      sweep(sorted, ro1.data(), q.num[0], q.den[0]);
      sweep(sorted, ro0.data(), q.num[1], q.den[1]);
    }
  }
  for (int p = 0; p < 2; ++p)
    for (int h = 0; h < kNumHands; ++h) {
      double num = 0, den = 0;
      for (const Part& q : parts)
        if (!q.num[p].empty()) num += q.num[p][h], den += q.den[p][h];
      (p ? out1 : out0)[h] = den > 0 ? static_cast<float>(num / den) : 0.f;
    }
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  std::vector<int> board = nlhe::parse_cards(argv[1]);
  std::vector<float> in(2 * nlhe::kNumHands), out(2 * nlhe::kNumHands, 0.f);
  if (std::fread(in.data(), sizeof(float), in.size(), stdin) != in.size()) return 3;
  const float *r0 = in.data(), *r1 = r0 + nlhe::kNumHands;
  float *out0 = out.data(), *out1 = out0 + nlhe::kNumHands;
  if (board.size() == 3) flop_equity(board, r0, r1, out0, out1);
  else nlhe::checkdown_equity(board, (1ull << 52) - 1, r0, r1, out0, out1);
  return std::fwrite(out.data(), sizeof(float), out.size(), stdout) == out.size() ? 0 : 4;
}
