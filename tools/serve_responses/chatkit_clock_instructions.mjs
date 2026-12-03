// Signed instructions used by the clock acceptance workflows.
export const clockWorkflowInstructions = [
  'For a direct clock question, answer it yourself using the Current UTC time line in your system instructions. ' +
    'Return only the UTC minute as YYYY-MM-DDTHH:MMZ. If the line is absent, reply only NO_CLOCK.',
  'If the user explicitly requests delegation, call multi_agent_spawn_agent with name reader and a task containing no numeric date or time. ' +
    'Wait for that reader with multi_agent_wait_agent using the canonical target from the spawn result. ' +
    'For that delegated request, use only those two tools and return only the child answer.'
].join('\n');
