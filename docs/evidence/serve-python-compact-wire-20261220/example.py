from tools.serve_responses.compact_client import compact_window, compact_window_async
from tools.serve_responses.write_client import single_write_client

def continue_from_compact_window(client, model, history, next_question, beta=False):
    window = compact_window(client, {"model": model, "input": history}, beta=beta)
    return single_write_client(client).responses.create(
        model=model,
        input=[*window.to_dict()["output"], {"role": "user", "content": next_question}],
    )

async def continue_from_compact_window_async(client, model, history, next_question, beta=False):
    window = await compact_window_async(client, {"model": model, "input": history}, beta=beta)
    return await single_write_client(client).responses.create(
        model=model,
        input=[*window.to_dict()["output"], {"role": "user", "content": next_question}],
    )
