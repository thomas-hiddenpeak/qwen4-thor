#include "q4t/test.h"
#include "q4t/server/file_audio.h"
int AudioWorkerFixture(int, char**);
int GrammarProcessFixture(int, char**);
#include "q4t/server/structured_decoder.h"
#include "q4t/server/object_store.h"
#include "q4t/server/tool_result_schema.h"
#include "q4t/server/program_worker.h"
#include "q4t/server/file_document_worker.h"
#include "q4t/server/file_pdf.h"
#include "q4t/server/file_video.h"
#include "q4t/server/file_webp.h"
#include "q4t/server/skill_worker.h"
#include <fstream>
#include <string>
int FilesApiFixture(int argc, char** argv);
int main(int argc, char** argv) {
  if (int s = q4t::server::MaybeRunGrammarWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunObjectWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunToolResultWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunProgramWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunFileVideoWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunFileDocumentWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunFilePdfWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunFileWebpWorker(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunSkillWorker(argc, argv); s >= 0) return s;
  if (int s = FilesApiFixture(argc, argv); s >= 0) return s;
  if (int s = AudioWorkerFixture(argc, argv); s >= 0) return s;
  if (int s = q4t::server::MaybeRunFileAudioWorker(argc, argv); s >= 0) return s;
  if (int s = GrammarProcessFixture(argc, argv); s >= 0) return s;
  std::string filter, required;
  bool list = false, allow_skips = false, has_filter = false;
  for (int i = 1; i < argc; ++i) {
    const std::string arg = argv[i];
    if (arg == "--list" && !list) {
      list = true;
    } else if (arg == "--allow-skips" && !allow_skips) {
      allow_skips = true;
    } else if (arg == "--required-list" && required.empty() && i + 1 < argc) {
      required = argv[++i];
      if (required.empty()) return 2;
    } else if (!arg.starts_with('-') && !has_filter) {
      filter = arg;
      has_filter = true;
    } else {
      std::fprintf(stderr, "Invalid test arguments\n");
      return 2;
    }
  }
  if ((!required.empty() && (has_filter || allow_skips || list)) ||
      (list && (has_filter || allow_skips))) return 2;
  if (list) {
    for (const auto& c : q4t::test::Registry())
      std::printf("%s\n", c.name.c_str());
    return q4t::test::Registry().empty() ? 2 : 0;
  }
  std::vector<std::string> names;
  if (!required.empty()) {
    std::ifstream input(required);
    if (!input) return 2;
    std::string name;
    while (std::getline(input, name)) {
      if (!name.empty() && name.back() == '\r') name.pop_back();
      if (!name.empty() && !name.starts_with('#')) names.push_back(name);
    }
    if (input.bad()) return 2;
  } else {
    for (const auto& c : q4t::test::Registry())
      if (c.name.find(filter) != std::string::npos) names.push_back(c.name);
  }
  return q4t::test::RunTests(names, allow_skips);
}
