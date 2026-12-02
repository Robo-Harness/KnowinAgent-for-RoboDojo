import base64
import email.parser
import email.policy
import io
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
from PIL import Image

from knowin_agent.perception import CachedDepth, CachedSegmenter, HttpPointDepth, HttpSegmenter, NativeDepth, PerceptionError
from knowin_agent.perception.services import encode_png
from knowin_agent.runtime.backend import CameraFrame

H, W = 24, 32


def parse_form(handler) -> dict:
    body = handler.rfile.read(int(handler.headers["Content-Length"]))
    raw = f"Content-Type: {handler.headers['Content-Type']}\r\n\r\n".encode() + body
    message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(raw)
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in message.iter_parts()}


class Stub(BaseHTTPRequestHandler):
    requests: list = []
    depth_headers = {"X-Pointcloud-Unit": "metre", "X-Pointcloud-Frame": "camera_optical"}
    fail = False
    size_delta = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        form = parse_form(self)
        Stub.requests.append((self.path, form))
        if Stub.fail:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"model crashed")
            return
        image = np.asarray(Image.open(io.BytesIO(form["image"])))
        h, w = image.shape[0], image.shape[1] + Stub.size_delta
        if self.path == "/v1/segment":
            mask = np.zeros((h, w), dtype=np.uint8)
            mask[5:10, 6:12] = 255
            png = io.BytesIO()
            Image.fromarray(mask).save(png, format="PNG")
            encoded = base64.b64encode(png.getvalue()).decode()
            body = json.dumps({"width": w, "height": h, "masks": [
                {"score": 0.6, "box_xyxy": [6, 5, 11, 9], "mask_png_base64": encoded},
                {"score": 0.9, "box_xyxy": [6, 5, 11, 9], "mask_png_base64": encoded},
                {"score": 0.3, "box_xyxy": [0, 0, 1, 1], "mask_png_base64": encoded},
            ]}).encode()
            headers = {"Content-Type": "application/json"}
        else:
            points = np.zeros((h, w, 3), dtype="<f4")
            points[..., 2] = 0.5
            points[0, 0, 2] = np.nan
            points[0, 1, 2] = -1.0
            buffer = io.BytesIO()
            np.save(buffer, points, allow_pickle=False)
            body = buffer.getvalue()
            headers = {"Content-Type": "application/octet-stream", **Stub.depth_headers}
        self.send_response(200)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    Stub.requests, Stub.fail, Stub.size_delta = [], False, 0
    Stub.depth_headers = {"X-Pointcloud-Unit": "metre", "X-Pointcloud-Frame": "camera_optical"}
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def rgb():
    image = np.zeros((H, W, 3), dtype=np.uint8)
    image[..., 0] = np.arange(W, dtype=np.uint8)[None, :] * 4
    return image


def test_segmenter_posts_multipart_and_decodes_masks(server):
    masks = HttpSegmenter(server).segment(rgb(), "red block", max_masks=4, min_score=0.5)
    path, form = Stub.requests[0]
    assert path == "/v1/segment"
    assert form["text"] == b"red block" and form["min_score"] == b"0.5" and form["max_masks"] == b"4"
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(form["image"]))), rgb())
    assert [m.score for m in masks] == [0.9, 0.6]
    assert masks[0].mask.dtype == bool and masks[0].pixels == 30 and masks[0].box_xyxy == (6.0, 5.0, 11.0, 9.0)


def test_point_depth_returns_z_with_nan_for_invalid(server):
    frame = CameraFrame("head", rgb())
    depth = HttpPointDepth(server).depth(frame)
    path, form = Stub.requests[0]
    assert path == "/v1/pointcloud" and form["output_dtype"] == b"float32" and form["compression"] == b"none"
    assert depth.shape == (H, W) and np.isnan(depth[0, :2]).all() and np.all(depth[1:] == 0.5)


def test_point_depth_rejects_contract_mismatch(server):
    Stub.depth_headers = {"X-Pointcloud-Unit": "millimetre"}
    with pytest.raises(PerceptionError, match="contract mismatch"):
        HttpPointDepth(server).depth(CameraFrame("head", rgb()))


def test_http_errors_become_perception_errors(server):
    Stub.fail = True
    with pytest.raises(PerceptionError, match="HTTP 500: model crashed"):
        HttpSegmenter(server).segment(rgb(), "x")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = f"http://127.0.0.1:{s.getsockname()[1]}"
    with pytest.raises(PerceptionError, match="unreachable"):
        HttpPointDepth(closed, timeout=2).depth(CameraFrame("head", rgb()))


def test_size_mismatch_is_rejected(server):
    Stub.size_delta = 1
    with pytest.raises(PerceptionError, match="segmentation response is 33x24, image is 32x24"):
        HttpSegmenter(server).segment(rgb(), "a")
    with pytest.raises(PerceptionError, match="returned 33x24 points, image is 32x24"):
        HttpPointDepth(server).depth(CameraFrame("head", rgb()))
    with pytest.raises(PerceptionError, match="expected an HxWx3"):
        encode_png(np.zeros((4, 4)))


def test_env_urls(monkeypatch):
    monkeypatch.setenv("KNOWIN_AGENT_SAM3_URL", "http://seg.example:9/")
    monkeypatch.setenv("KNOWIN_AGENT_DEPTH_URL", "http://depth.example:9")
    assert HttpSegmenter().base_url == "http://seg.example:9"
    assert HttpPointDepth().base_url == "http://depth.example:9"
    monkeypatch.delenv("KNOWIN_AGENT_SAM3_URL")
    assert HttpSegmenter().base_url == "http://127.0.0.1:8035"


def test_caches_hit_on_same_image_and_text(server):
    seg = CachedSegmenter(HttpSegmenter(server))
    first = seg.segment(rgb(), "red block")
    again = seg.segment(rgb().copy(), "red block")
    seg.segment(rgb(), "blue ring")
    assert seg.calls == 2 and seg.hits == 1 and len(Stub.requests) == 2
    assert [m.score for m in again] == [m.score for m in first]
    with pytest.raises(ValueError):
        again[0].mask[0, 0] = True

    depth = CachedDepth(HttpPointDepth(server), maxsize=1)
    depth.depth(CameraFrame("head", rgb()))
    depth.depth(CameraFrame("left_wrist", rgb()))
    other = rgb()
    other[0, 0] = 255
    depth.depth(CameraFrame("head", other))
    depth.depth(CameraFrame("head", rgb()))  # evicted by the LRU bound
    assert depth.calls == 3 and depth.hits == 1


def test_native_depth():
    frame = CameraFrame("head", rgb(), depth=np.full((H, W), 0.7))
    frame.depth[0, 0] = 0.0
    out = NativeDepth().depth(frame)
    assert np.isnan(out[0, 0]) and out[1, 1] == 0.7 and frame.depth[0, 0] == 0.0
    assert NativeDepth().depth(CameraFrame("head", rgb())) is None
