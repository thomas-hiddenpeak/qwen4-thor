"""Supplemental pre-preparation fixtures for file, image, frame and audio admission."""
import base64
import io
from pathlib import Path
import wave


def fixtures(root: Path):
    def b64(path):
        return base64.b64encode((root / "tests/fixtures" / path).read_bytes()).decode()

    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(3200))
    image = "data:image/png;base64," + b64("file_images/original.png")
    audio = dict(type="input_audio", input_audio=dict(
        format="wav", data=base64.b64encode(data.getvalue()).decode()))
    pdf = dict(type="file", file=dict(filename="sample.pdf",
        file_data="data:application/pdf;base64," + b64("file_nested/page.pdf")))
    user = {"image": [dict(type="image_url", image_url=dict(url=image, detail="low"))],
            "video": [dict(type="video_frames", video_frames=[image, image], video_timestamps=[0, 1])],
            "pdf": [pdf], "audio": [audio], "pdf-audio": [pdf, audio]}
    for name, content in user.items():
        base = dict(messages=[dict(role="user", content=content)], parse_response=False)
        for mode, props, expected in (("unset", {}, True), ("null", dict(response_format=None), True),
                                     ("text", dict(response_format=dict(type="text")), True),
                                     ("json", dict(response_format=dict(type="json_object")), False)):
            yield f"{name}/{mode}", dict(base, **props), expected
