#include "tests/server_responses_program_execution_test.cpp"

Q4T_TEST(shell_file_link_regression) {
  Fixture fixture;
  ObjectStore objects(fixture.options);
  auto request = HostedRequest(Parse(R"({"type":"container_auto"})"));
  Set(&request, "max_tool_calls", Number(2));
  ResponsesExecution run(objects);
  std::string wire;
  bool waiting = false;
  Q4T_CHECK(HasHostedShell() && Ok(run.Prepare(request, Config(), Access(), 42)) &&
            Ok(run.Begin(&wire)) &&
            run.Append(Code("const r=await tools.shell({commands:['printf X >> "
                            "count; cat count']});text(r.output[0].stdout);"), {}, &wire) &&
            Ok(run.RunPrograms(1, &waiting, Silent)) && !waiting);
  ResponsesGenerationPlan next;
  Q4T_CHECK(Ok(run.ContinueFileSearch(12, Config(), {}, &next)));
  Q4T_CHECK(run.Append(Text("证😀(sandbox:/mnt/data/count)"), {}, &wire) &&
            run.CitePythonFiles(&wire));
  std::printf("annotation=%d\n", wire.find("response.output_text.annotation.added")!=wire.npos);
  Q4T_CHECK(wire.find("response.output_text.annotation.added")!=wire.npos);
  return true;
}
