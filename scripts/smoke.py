"""Exercise SpaceCam over HTTP with a disposable project directory."""
import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parents[1]


def request(origin, route, *, method="GET", data=None, status=200):
    headers = {}
    if isinstance(data, dict):
        data = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    try:
        response = urlopen(Request(origin + route, data, headers=headers, method=method), timeout=8)
    except HTTPError as exc:
        response = exc
    with response:
        body = response.read()
        assert response.code == status, (request, route, response.code, status, body)
        return json.loads(body) if body and response.headers.get_content_type() == "application/json" else body


@contextlib.contextmanager
def server(storage):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(port)],
        cwd=BASE, env=dict(os.environ, SPACECAM_PROJECTS=str(storage)),
    )
    try:
        for _ in range(60):
            try:
                request(origin, "/api/system")
                break
            except (OSError, URLError):
                if process.poll() is not None:
                    raise RuntimeError("Uvicorn did not start")
                time.sleep(0.2)
        else:
            raise RuntimeError("Server did not respond")
        yield origin
    finally:
        if process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        process.wait(timeout=10)


def main():
    with tempfile.TemporaryDirectory(prefix="spacecam-smoke-") as tmp:
        storage = Path(tmp)
        with server(storage) as origin:
            assert b"SpaceCam" in request(origin, "/")
            assert request(origin, "/api/projects") == []
            project = request(origin, "/api/projects", method="POST", data={"name": "  测试场景  "}, status=201)
            assert request(origin, "/api/album") == {"album": 1, "items": []}
            assert project["name"] == "测试场景"
            route = "/api/projects/" + project["id"]
            request(origin, route + "/ready", method="POST", status=422)
            request(origin, route + "/media?name=empty.mp4", method="PUT", data=b"", status=422)
            assert not list((storage / project["id"] / "videos").iterdir())
            clip = storage / "transport-fixture.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10",
                "-t", "1", "-c:v", "libx264", "-threads", "1", str(clip),
            ], check=True)
            payload = clip.read_bytes()
            media = request(origin, route + "/media?name=clip.mp4", method="PUT", data=payload, status=201)
            assert (storage / project["id"] / "videos" / media["file"]).read_bytes() == payload
            request(origin, route + "/media?name=second.mp4", method="PUT", data=payload, status=409)
            request(origin, route + "/media?name=clip.exe", method="PUT", data=b"invalid", status=415)
            request(origin, route + "/reconstruct", method="POST", status=409)
            ready = request(origin, route + "/ready", method="POST")
            assert ready["status"] == "ready" and ready["progress"] == 0
            assert request(origin, route + "/ready", method="POST") == ready
            assert len(request(origin, "/api/system")["qualities"]) == 4
            request(origin, route + "/reconstruct?quality=invalid", method="POST", status=422)
            request(origin, route + "/log", status=404)
            request(origin, route + "/media?name=extra.jpg", method="PUT", data=b"extra", status=409)
            request(origin, route, method="PATCH", data={"name": "保存后的项目"})
        with server(storage) as origin:
            saved = request(origin, route)
            assert saved["name"] == "保存后的项目" and len(saved["media"]) == 1
            assert saved["status"] == "ready" and saved["progress"] == 0
            request(origin, route, method="DELETE", status=204)
            request(origin, route, status=404)
            assert request(origin, "/api/projects") == []
    print("PASS: page, create, streamed upload, confirmation gate, reload, rename, delete")


if __name__ == "__main__":
    main()
