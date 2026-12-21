import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
const reader = await import(pathToFileURL(resolve(process.argv[2], "tools/serve_responses/stream_client.mjs")));
const outputs = {};
for (const entry of JSON.parse(readFileSync(0, "utf8"))) {
  const {request, history, answer, result, name} = entry;
  const initial = JSON.stringify(entry);
  const options = {request, toolHistory: history};
  outputs[name] = [];
  for (const gate of ["claim", "output"]) {
    try {
      if (gate === "claim") {
        assert.deepEqual(reader.responseClientCalls(answer, options), answer.output.slice(-1));
      } else {
        const items = reader.responseToolOutputs(answer, new Map([["call_a", result]]),
          { ...options, responseId: answer.id });
        assert.deepEqual(items, [{ type: "function_call_output", call_id: "call_a", output: result }]);
      }
      outputs[name].push("accepted");
    } catch (exc) {
      assert.ok(exc instanceof reader.ResponseStreamProtocolError);
      assert.equal(exc.response_id, answer.id);
      outputs[name].push(exc.message);
    }
    assert.equal(JSON.stringify(entry), initial);
  }
}
console.log(JSON.stringify(outputs));
