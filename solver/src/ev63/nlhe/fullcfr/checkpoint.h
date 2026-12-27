// Included in the local app-ev Solver. Only the packed per-hand flop search
// deals all 49 x 48 runouts with no sampling credits or opening to restore.
bool check_flop(double limit) {
  if (!o.direct || !o.packed || o.groups || o.kr != 48 || o.kf != 48 ||
      o.tmem || !opening.empty() || !earlier.empty() || !tsel.empty() ||
      o.avg_river || o.time_s || o.lock != -1 || frzT || frzR)
    throw std::runtime_error("continuous checks require the unlocked packed flop engine");
  // display63 normalizes the flop averages and switches into evaluation
  // mode. Give it private rows and keep the actual regret tables frozen.
  const auto saved = o;
  auto original = SF;
  auto policy = flop_rows();
  for (size_t n = 0; n < SF.size(); ++n)
    if (SF[n]) SF[n] = policy[n].data();
  probing = true;
  const bool pass = display63(limit);
  SF.swap(original);
  o = saved;
  probing = local_br63 = frzT = frzR = false;
  root_actions63.clear();
  return pass;
}

// Everything a later process needs to go on exactly where this one stopped:
// regrets, averages, update counts and the values kept between lazy visits.
// The sampler holds no state here, because check_flop requires every runout.
static constexpr uint64_t kProgress = 0x31676f7270706c6bull;
template <class F> void progress_tables(F each) {
  each(&done, sizeof done);
  each(kF, sizeof kF);
  each(cntT, sizeof cntT);
  each(cntR.data(), cntR.size() * sizeof cntR[0]);
  for (size_t n = 0; n < G.nd.size(); ++n) if (RF[n]) {
    const size_t bytes = size_t(G.nd[n].num_children) * NS * sizeof(float);
    each(RF[n], bytes);
    each(SF[n], bytes);
  }
  for (int p = 0; p < 2; ++p) {
    const size_t turn = size_t(49) * G.rows[1][p] * NS * sizeof(float);
    each(RT[p], turn);
    each(ST[p], turn);
    each(RR[p], rr_bytes(p));
    if (o.half) each(RRs[p], size_t(49) * 49 * G.rows[2][p] * sizeof(float));
    each(lzh[p].data(), lzh[p].size() * sizeof(LzHead));
    if (lzv[p]) each(lzv[p], lzh[p].size() * NS * sizeof(float));
  }
}
void progress_header(uint64_t* h) {
  h[0] = kProgress;
  regret_header(h + 1);
  h[9] = 0;
  progress_tables([&](void*, size_t bytes) { h[9] += bytes; });
}
// Failing to save must not lose the finished solve, so it is only reported.
void save_progress(const std::string& path) {
  uint64_t h[10];
  progress_header(h);
  FILE* f = std::fopen(path.c_str(), "wb");
  bool ok = f && std::fwrite(h, sizeof h, 1, f) == 1;
  if (ok) progress_tables([&](void* data, size_t bytes) {
    ok = ok && (!bytes || std::fwrite(data, 1, bytes, f) == bytes);
  });
  if (f) ok = std::fclose(f) == 0 && ok;
  if (!ok) std::remove(path.c_str());
  std::printf("{\"saved\":%s,\"done\":%d}\n", ok ? "true" : "false", done);
  std::fflush(stdout);
}
void load_progress(const std::string& path) {
  uint64_t h[10], want[10];
  progress_header(want);
  FILE* f = std::fopen(path.c_str(), "rb");
  bool ok = f && std::fread(h, sizeof h, 1, f) == 1 && !std::memcmp(h, want, sizeof h);
  if (ok) progress_tables([&](void* data, size_t bytes) {
    ok = ok && (!bytes || std::fread(data, 1, bytes, f) == bytes);
  });
  char extra;
  ok = ok && std::fread(&extra, 1, 1, f) == 0;
  if (f) std::fclose(f);
  if (!ok) throw std::runtime_error("saved progress does not match this solve");
  std::printf("{\"continued\":%d}\n", done);
  std::fflush(stdout);
}
