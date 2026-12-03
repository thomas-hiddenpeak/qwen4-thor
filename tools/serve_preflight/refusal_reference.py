"""Expected final-answer framing guidance for native prompt parity tests."""

REFUSAL = (
    "# Response encoding\n\nWhen declining a request, enclose the reason "
    "for declining between <q4t_refusal> and </q4t_refusal>. For every "
    "answer that fulfills the request, begin directly with the answer and "
    "use the requested text, JSON, or tool format. Leave such answers "
    "unwrapped."
)
