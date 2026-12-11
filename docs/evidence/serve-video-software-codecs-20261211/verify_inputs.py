"""Check the actual two model inputs against all 12 original RGB frames."""
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    directory = Path(__file__).resolve().parent
    clips = json.loads((directory / 'device.json').read_bytes())['clips']
    red, blue = bytes([255, 0, 0]), bytes([0, 0, 255])
    fixtures = [
        ('one.mp4', ['qtdemux', '!', 'h265parse', '!', 'libde265dec', 'max-threads=1'], [red, blue]),
        ('two.webm', ['matroskademux', '!', 'av1parse', '!', 'av1dec'], [blue, red]),
    ]
    for name, decoder, halves in fixtures:
        path = directory / 'inputs' / name
        encoded = path.read_bytes()
        row = clips[name]
        if len(encoded) != row['bytes'] or hashlib.sha256(encoded).hexdigest() != row['sha256']:
            raise ValueError(f'{name} differs from the model input')
        if (row['width'], row['height'], row['frames'], row['fps'], row['duration_ns']) != (
                96, 64, 12, 4, 3_000_000_000):
            raise ValueError(f'{name} has unexpected timing or geometry')
        expected = b''.join(color * (96 * 64 * 6) for color in halves)
        if hashlib.sha256(expected).hexdigest() != row['input_rgb_sha256']:
            raise ValueError(f'{name} differs from the original RGB stimulus')
        decoded = subprocess.run([
            'gst-launch-1.0', '-q', 'filesrc', 'location=' + str(path),
            '!', *decoder, '!', 'videoconvert', '!', 'video/x-raw,format=RGB',
            '!', 'fdsink', 'fd=1',
        ], check=True, capture_output=True, timeout=30).stdout
        if len(decoded) != len(expected):
            raise ValueError(f'{name} decoded to an unexpected number of RGB samples')
        error = max(abs(a - b) for a, b in zip(decoded, expected))
        if error > 8:
            raise ValueError(f'{name} has a channel error of {error}')
        print(f'{name}: 12 frames, maximum channel error {error}/255')


if __name__ == '__main__':
    main()
