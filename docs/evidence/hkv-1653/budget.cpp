// Invoke the checked-out Q4T admission calculator, with no CUDA or model.
#include <cassert>
#include <cstdint>
#include <iostream>
#include <string>

#include "q4t/runtime/memory_budget.h"

namespace {
constexpr size_t kTotal = 131920637952ULL;
constexpr size_t kWeights = 83995036096ULL;
constexpr size_t kMiB = 1ULL << 20;

void Emit(int len, int seq, int chunk, const std::string& mode) {
  q4t::runtime::BudgetModelParams p;
  p.has_mtp = mode != "plain";
  q4t::runtime::BudgetRequest r;
  r.max_prefill = chunk;
  r.max_len = len;
  r.max_seq = seq;
  r.main_workspace_bytes = 128 * kMiB + 270240ULL * chunk;
  if (p.has_mtp) {
    r.mtp_workspace_bytes = 96 * kMiB + 403048ULL * chunk + 2048;
    r.mtp_weights_bytes = 5214301696ULL;
    r.mtp_load_host_bytes = 3355443200ULL;
    r.extra_fixed_bytes = 32 * kMiB;
  }
  if (mode == "explicit") r.seq_capacities.assign(seq, len);
  if (mode == "mixed") r.seq_capacities = {208896, 65536, 65536, 65536};
  // Upper virtual ceiling forces the calculator to report *uncapped* demand.
  const auto full =
      q4t::runtime::ComputeMemoryBudget(p, r, kWeights, 1ULL << 42);
  assert(full.feasible && !full.capped);
  const auto actual = q4t::runtime::ComputeMemoryBudget(p, r, kWeights, kTotal);
  std::cout << mode << ',' << len << ',' << seq << ',' << chunk << ','
            << actual.budget << ',' << (actual.feasible && !actual.capped)
            << ',' << full.main_workspace << ',' << full.mtp_workspace << ','
            << full.forward_buffers << ',' << full.ple_working << ','
            << full.fixed << ',' << full.state_pool << ',' << full.per_request
            << ',' << full.startup_peak << ',' << full.runtime_peak << ','
            << full.estimated_total << '\n';
}
}  // namespace

int main() {
  std::cout << "mode,capacity,slots,chunk,budget_B,admitted,main_ws_B,"
               "draft_ws_B,forward_B,PLE_B,fixed_B,state_B,request_B,"
               "startup_B,runtime_B,estimate_B\n";
  for (auto mode : {"plain", "k3", "explicit"}) {
    for (int len : {32768, 131072, 262144}) {
      for (int seq = 1; seq <= 64; ++seq) Emit(len, seq, 2048, mode);
      for (int p : {4096, 8192}) Emit(len, 1, p, mode);
    }
    Emit(8192, 1, 2048, mode);
    Emit(208896, 4, 4096, mode);
  }
  Emit(208896, 4, 4096, "mixed");
}
