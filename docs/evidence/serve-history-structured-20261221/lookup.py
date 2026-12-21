"""Exercise replay-only lookups in an extracted standalone reader."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

sys.path.insert(0, str(Path(sys.argv[1]).resolve()/'tools/serve_responses'))
from stream_client import recover_stored_write, ResponseStreamProtocolError


def probe(options, cases):
    for row, valid in cases:
        page = dict(object="list", data=[row], first_id=row["id"], last_id=row["id"], has_more=False)
        client = Mock()
        post = client.with_options.return_value.post
        post.return_value = page
        request = dict(items=[dict(id=row["id"])])
        try:
            result = recover_stored_write(client, "/v1/conversations/conv_x/items", request, **options)
        except ResponseStreamProtocolError:
            assert not valid
        else:
            assert valid and result == page
        post.assert_called_once()
        assert post.call_args.args == ("/conversations/conv_x/items",)
        assert post.call_args.kwargs["body"] == dict(request, q4t_replay_only=True)


probe(**json.load(sys.stdin))
