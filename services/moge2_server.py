"""Reference FastAPI server for MoGe-2 metric point maps (`POST /v1/pointcloud`).

Implements the HTTP contract documented in `docs/perception-services.md` and consumed by
`knowin_agent.perception.services.HttpPointDepth`.

Prerequisites (install in a dedicated GPU environment):
    pip install fastapi uvicorn python-multipart pillow numpy torch huggingface_hub
    # Plus MoGe: https://github.com/microsoft/MoGe

Usage:
    CUDA_VISIBLE_DEVICES=0 python services/moge2_server.py
    # Optional overrides: MOGE2_CHECKPOINT=/local/model.pt, MOGE2_REPO_ID=dan-knowin/MoGe2_manipulation_v0.1
"""

from __future__ import annotations

import io
import os
import threading
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from PIL import Image

DEFAULT_REPO_ID = "dan-knowin/MoGe2_manipulation_v0.1"
DEFAULT_FILENAME = "model.pt"

app = FastAPI(title="KnowinAgent MoGe-2 Metric Point-Map Service")
_LOCK = threading.Lock()
_MODEL: Any = None
_DEVICE: str = "cuda"


def encode_pointcloud_npy(points: np.ndarray, valid_mask: np.ndarray | None = None) -> bytes:
    """Serialize an HxWx3 float32 point map into an uncompressed little-endian `.npy` payload."""
    arr = np.asarray(points, dtype="<f4").copy()
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError(f"expected HxWx3 point map, got shape {arr.shape}")
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.shape != arr.shape[:2]:
            raise ValueError(f"valid_mask shape {mask.shape} does not match points {arr.shape[:2]}")
        arr[~mask] = np.nan
    buf = io.BytesIO()
    np.save(buf, arr, allow_pickle=False)
    return buf.getvalue()


def _load_model():
    global _MODEL, _DEVICE
    if _MODEL is not None:
        return _MODEL
    import torch
    from huggingface_hub import hf_hub_download
    from moge.model.v2 import MoGeModel

    ckpt_path = os.environ.get("MOGE2_CHECKPOINT")
    if not ckpt_path:
        repo_id = os.environ.get("MOGE2_REPO_ID", DEFAULT_REPO_ID)
        filename = os.environ.get("MOGE2_FILENAME", DEFAULT_FILENAME)
        ckpt_path = hf_hub_download(repo_id, filename)
    checkpoint = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    model = MoGeModel(**checkpoint["model_config"])
    model.load_state_dict(checkpoint["model"], strict=True)
    _DEVICE = os.environ.get("MOGE2_DEVICE", "cuda" if torch.cuda.is_available() else "cpu")
    _MODEL = model.to(_DEVICE).eval()
    return _MODEL


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "loaded": _MODEL is not None}


@app.post("/v1/pointcloud")
async def pointcloud(
    image: UploadFile = File(...),
    output_dtype: str = Form("float32"),
    compression: str = Form("none"),
) -> Response:
    if output_dtype != "float32":
        raise HTTPException(status_code=400, detail=f"unsupported output_dtype {output_dtype!r}; expected 'float32'")
    if compression != "none":
        raise HTTPException(status_code=400, detail=f"unsupported compression {compression!r}; expected 'none'")
    try:
        raw = await image.read()
        rgb = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.float32) / 255.0
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"invalid image: {exc}") from exc

    import torch

    with _LOCK:
        model = _load_model()
        tensor = torch.from_numpy(rgb).permute(2, 0, 1).to(_DEVICE)
        with torch.inference_mode():
            output = model.infer(tensor)
        points = output["points"].detach().cpu().numpy()
        mask = output["mask"].detach().cpu().numpy() if "mask" in output and output["mask"] is not None else None

    payload = encode_pointcloud_npy(points, mask)
    return Response(
        content=payload,
        media_type="application/octet-stream",
        headers={
            "X-Pointcloud-Unit": "metre",
            "X-Pointcloud-Frame": "camera_optical",
            "X-Pointcloud-Compression": "none",
        },
    )


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("DEPTH_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", os.environ.get("DEPTH_PORT", "8034")))
    if os.environ.get("MOGE2_PRELOAD", "1") == "1":
        _load_model()
    uvicorn.run(app, host=host, port=port)
