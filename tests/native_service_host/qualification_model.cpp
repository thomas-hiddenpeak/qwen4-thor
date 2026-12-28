// Offline issuer regression. Use a new directory under the host test root.
#include "native_business_pack.h"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>

namespace {
using namespace q4t::service::native;
using namespace q4t::service::native::registration;
using evidence::CheckModelArguments;
using evidence::CheckQualificationModel;

void Refuse(auto operation) {
  try {
    operation();
  } catch (const std::runtime_error&) {
    return;
  }
  throw std::runtime_error("invalid qualification accepted");
}

void Run(const std::filesystem::path& root) {
  namespace fs = std::filesystem;
  if (!fs::create_directory(root) || fs::canonical(root) != root)
    throw std::runtime_error("expected a fresh, absolute fixture path");
  fs::create_directory(root / "ple");
  Json files = Object({});
  for (const char* name :
       {"config.json", "tokenizer.json", "tokenizer_config.json"}) {
    std::ofstream(root / name) << "{}";
    files.object.emplace_back(name, String(Digest("{}")));
  }
  std::ofstream(root / "model.safetensors") << "data";
  std::ofstream(root / "ple/part.bin") << "part";
  const auto path = String(root.string());
  const auto flag = String("--model-dir");
  const auto proof = MeasureModel(root.string());
  const auto model = Object({
      {"format", String("q4t-qualification-model-v1")},
      {"model_dir", path},
      {"inventory", proof.inventory},
      {"content", proof.content},
      {"model_files", files},
  });
  CheckQualificationModel(model);
  CheckModelArguments(List({String("serve"), flag, path}), model);
  for (auto args : {List(), List({flag}), List({flag, String("/other")}),
                    List({flag, path, flag, path}),
                    List({flag, path, path, String("--model-dir=/other")}),
                    List({flag, Boolean(true)})}) {
    Refuse([&] { CheckModelArguments(args, model); });
  }
  const auto mismatch = String(std::string(64, '0'));
  for (const auto& [key, field] : {std::pair{"content", "sha256"},
                                   {"inventory", "model_assets_sha256"},
                                   {"model_files", "config.json"}}) {
    auto changed = model;
    auto item = Member(model, key);
    Set(item, field, mismatch);
    Set(changed, key, item);
    Refuse([&] { CheckQualificationModel(changed); });
  }
  std::ofstream(root / "model.safetensors") << "edit";
  Refuse([&] { CheckQualificationModel(model); });
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  try {
    Run(argv[1]);
    std::cout << "PASS measured content, inventory and argv (10 negatives)\n";
    return 0;
  } catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
  }
}
