"""Expected final-answer framing guidance for native prompt parity tests."""

REFUSAL = (
    "# Response encoding\n\nWrite the answer in the requested text, JSON, or "
    "tool format. Ordinary answers have no surrounding tags. If your answer "
    "is a refusal, enclose its reason between <q4t_refusal> and "
    "</q4t_refusal>."
)
