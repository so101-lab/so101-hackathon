"""Time N calls to the perception server from any machine: python time_call.py IMAGE TASK [URL] [N].

Standard library only, so it runs on the Mac without installing anything.
"""

import json
import statistics
import sys
import time
import urllib.request
import uuid
from pathlib import Path


def multipart(image: bytes, filename: str, task: str) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="task"\r\n\r\n{task}\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode(),
        image,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def main() -> None:
    image_path, task = Path(sys.argv[1]), sys.argv[2]
    url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8800"
    calls = int(sys.argv[4]) if len(sys.argv) > 4 else 5
    body, content_type = multipart(image_path.read_bytes(), image_path.name, task)
    round_trips, last = [], {}
    for _ in range(calls):
        request = urllib.request.Request(f"{url}/perceive", data=body, headers={"Content-Type": content_type})
        started = time.perf_counter()
        with urllib.request.urlopen(request, timeout=120) as response:
            last = json.load(response)
        round_trips.append((time.perf_counter() - started) * 1000)
    last.get("mask", {}) and last["mask"].pop("png_base64", None)
    last.pop("overlay_jpeg_base64", None)
    print(json.dumps(last, indent=1))
    print(f"round trip ms over {calls} calls: first {round_trips[0]:.0f}, "
          f"median of rest {statistics.median(round_trips[1:] or round_trips):.0f}")


if __name__ == "__main__":
    main()
