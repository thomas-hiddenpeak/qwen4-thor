// Construct a real legacy Batch handed to a queued Response. No model or HTTP.
#include <chrono>
#include <iostream>
#include <filesystem>
#include <stdexcept>
#include "src/server/object_protocol.h"
#include "q4t/server/batch_jobs.h"
#include "q4t/server/files.h"
#include "q4t/server/responses_jobs.h"
#include "q4t/server/responses_owner.h"
#include "q4t/server/lifetime.h"

using namespace q4t::server;
using namespace q4t::server::object_detail;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
ObjectReply Checked(ObjectReply r) {
  if (!r.ok()) throw std::runtime_error(r.code + " " + r.message);
  return r;
}

int main(int argc, char** argv) {
  if (int code = MaybeRunObjectWorker(argc, argv); code >= 0) return code;
  if (argc != 2 || !std::filesystem::is_empty(argv[1])) return 2;
  ObjectStoreOptions options;
  options.directory = argv[1];
  ObjectStore objects(options);
  const auto end = Clock::now() + 240s;
  BinaryAccess access{"client:alpha", end, {}};
  StateAccess state{access.scope, end, {}};
  ClientLimits client;
  client.id = "alpha";
  client.max_prompt_tokens = 4096;
  client.max_output_tokens = 16;
  client.max_body_bytes = 8 << 20;
  ChatPlanConfig config;
  config.model = "qwen3.8-flash-next";
  config.structured = true;
  config.client_limits = &client;
  auto request =
      Object({{"model", String(config.model)},
              {"input", String("Return just the integer 42. Do not include any "
                               "labels, punctuation or explanation.")},
              {"reasoning", Object({{"effort", String("none")}})},
              {"temperature", Number(0)},
              {"background", Boolean(true)},
              {"store", Boolean(true)},
              {"max_output_tokens", Json{}}});
  const auto line = OutputJson(Object({{"custom_id", String("legacy")},
                                       {"method", String("POST")},
                                       {"url", String("/v1/responses")},
                                       {"body", request}}));
  FileUpload file(objects, access, "multipart/form-data; boundary=b");
  Checked(file.Feed(
      "--b\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nbatch"
      "\r\n--b\r\nContent-Disposition: form-data; name=\"file\"; "
      "filename=\"legacy.jsonl\""
      "\r\n\r\n" +
          line + "\n\r\n--b--\r\n",
      end));
  BatchCreate create;
  create.input_file_id = Checked(file.Finish()).value.GetString("id");
  create.endpoint = "/v1/responses";
  create.metadata = Object();
  BatchState batches(objects);
  BatchResponseLink link;
  link.batch_id = Checked(batches.Create(access, create)).value.GetString("id");
  BatchValidation old(objects, link.batch_id, config);
  while (!old.Complete()) Checked(old.Step(access));
  const auto row = Checked(batches.Row(access, link.batch_id, 0));
  auto root = Checked(batches.Load(access, link.batch_id));
  if (root.value.Find("data")->Has("enqueued_input_tokens")) return 3;
  BatchInputRow input;
  Checked(batches.ReadInputRow(access, link.batch_id, 0, &input));
  Json frozen;
  Checked(BatchPreparation(objects).Read(access, link.batch_id, create.endpoint,
                                         input, row.value, &frozen));
  const auto& original = Field(frozen, "request");
  if (!original.Has("max_output_tokens") ||
      !original.Find("max_output_tokens")->IsNull() ||
      Field(frozen, "options").GetInt("max_output_tokens") != 16)
    return 4;
  link.scope = access.scope;
  link.response_id = frozen.GetString("id");
  link.request_id = "req_" + NewObjectId(ObjectKind::kToolRun);
  Checked(batches.StartRow(access, link.batch_id, 0, link.request_id, &link));
  ResponsesExecution batch(objects);
  Checked(
      batch.RestoreInputs(frozen, config, state, std::time(nullptr), &link));
  if (!batch.BindRateDomain(ClientRateDomain::kBatch)) return 5;
  auto enqueue = [&](ResponsesExecution& run) {
    auto control =
        std::make_shared<RequestControl>(run.Id(), "", end, client.id);
    run.BindBackgroundControl(control);
    std::string wire;
    Checked(run.Begin(&wire));
    return run.Id();
  };
  if (enqueue(batch) != link.response_id) return 6;
  client.max_output_tokens = 96;
  std::erase_if(request.object,
                [](const auto& kv) { return kv.first == "max_output_tokens"; });
  ResponsesExecution lower(objects);
  Checked(lower.Prepare(request, config, state, std::time(nullptr), true));
  const auto blocked = enqueue(lower);
  std::cout << OutputJson(Object({{"batch", String(link.batch_id)},
                                  {"original", String(link.response_id)},
                                  {"online", String(blocked)},
                                  {"unmetered", Boolean(true)},
                                  {"batch_limit", Number(16)},
                                  {"online_limit", Number(96)},
                                  {"batch_null", Boolean(true)},
                                  {"online_omitted", Boolean(true)}}))
            << "\n";
}
