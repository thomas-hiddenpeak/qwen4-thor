#include "probe.cpp"

Q4T_TEST(responses_read_holds_write_then_releases_before_next_poll) {
  Fixture f;
  ObjectStore store(f.options);
  auto budget = OptionalMemoryBudget::Service(Headroom);
  ResponsesExecution run(store);
  ChatPlanConfig config;
  config.model = "cpu";
  config.structured = true;
  std::string wire;
  Q4T_CHECK(Ok(run.Prepare(Dense(), config, Access(), 42)));
  Q4T_CHECK(Ok(run.Begin(&wire)));
  const auto path = "/v1/responses/" + run.Id();
  const auto stream = path + "?stream=true&include_obfuscation=false";
  const auto before = budget->Used();
  int fd[2];
  Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
  std::thread subscriber([&] {
    detail::HttpResponseContext http(fd[0]);
    ServeResponsesState(fd[0], store, "GET", stream, "", Access());
    http.FinishResponse();
    shutdown(fd[0], SHUT_WR);
  });
  std::string initial;
  char bytes[4096];
  while (initial.find("event: response.in_progress") == initial.npos) {
    ssize_t n = read(fd[1], bytes, sizeof(bytes));
    if (n <= 0) break;
    initial.append(bytes, n);
  }
  permitted = false;
  initial += Receive(fd[1]);
  subscriber.join();
  permitted = true;
  close(fd[0]);
  close(fd[1]);
  std::printf("subscribed=%zu before=%lu now=%lu\n", initial.size(), before, budget->Used());
  Q4T_CHECK(initial.starts_with("HTTP/1.1 200"));
  Q4T_CHECK(initial.find("event: response.in_progress") != initial.npos);
  Q4T_CHECK(initial.find("event: error") != initial.npos);
  Q4T_CHECK(initial.find("response_read_memory_exhausted") != initial.npos);
  Q4T_CHECK(initial.find("response.failed") == initial.npos);
  Q4T_CHECK(initial.find("response.completed") == initial.npos);
  Q4T_CHECK(initial.find("HTTP/1.1 503") == initial.npos);
  Q4T_CHECK(budget->Used() == before);
  Q4T_CHECK(Read(store, "GET", path).value.GetString("status") == "in_progress");
  Q4T_CHECK(Finish(&run, &wire));
  for (const auto& target : {path, path + "/input_items", stream + "&starting_after=1"}) {
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    const auto baseline = budget->Used();
    uint64_t observed = 0;
    {
      detail::HttpResponseContext http(fd[0]);
      http.SetBeforeTerminal([](void* out) noexcept {
        *static_cast<uint64_t*>(out) = OptionalMemoryBudget::Service()->Used();
      }, &observed);
      ServeResponsesState(fd[0], store, "GET", target, "", Access());
      http.FinishResponse();
    }
    shutdown(fd[0], SHUT_WR);
    const auto receipt = Receive(fd[1]);
    close(fd[0]);
    close(fd[1]);
    std::printf("during=%lu released=%lu bytes=%zu\n", observed - baseline, budget->Used() - baseline, receipt.size());
    Q4T_CHECK(receipt.starts_with("HTTP/1.1 200"));
    Q4T_CHECK(observed > baseline && budget->Used() == baseline);
    if (target.starts_with(stream)) {
      Q4T_CHECK(receipt.find("response.completed") != receipt.npos);
      Q4T_CHECK(receipt.find("event: response.created") == receipt.npos);
    }
    Q4T_CHECK(socketpair(AF_UNIX, SOCK_STREAM, 0, fd) == 0);
    close(fd[1]);
    {
      detail::HttpResponseContext http(fd[0]);
      ServeResponsesState(fd[0], store, "GET", target, "", Access());
    }
    close(fd[0]);
    Q4T_CHECK(budget->Used() == baseline);
  }
  return true;
}
