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
