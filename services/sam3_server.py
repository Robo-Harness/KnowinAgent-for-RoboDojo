"""Reference FastAPI server for SAM 3 text-prompted segmentation (`POST /v1/segment`).

Implements the HTTP contract documented in `docs/perception-services.md` and consumed by
`knowin_agent.perception.services.HttpSegmenter`.

Prerequisites (install in a dedicated GPU environment):
    pip install fastapi uvicorn python-multipart pillow numpy torch
    # Plus the official SAM 3 package: https://github.com/facebookresearch/sam3

Usage:
    CUDA_VISIBLE_DEVICES=0 SAM3_CHECKPOINT=/path/to/sam3.pt python services/sam3_server.py
"""

from __future__ import annotations

import base64
import io
import os
import threading
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image

app = FastAPI(title="KnowinAgent SAM 3 Segmentation Service")
_LOCK = threading.Lock()
_PROCESSOR: Any = None


def encode_mask_png(mask: np.ndarray) -> str:
    """Encode a 2D boolean/binary mask as a base64 single-channel PNG (0 / 255)."""
    arr = np.asarray(mask)
    if arr.ndim == 3:
        arr = arr.squeeze()
    if arr.ndim != 2:
        raise ValueError(f"expected a 2D mask, got shape {arr.shape}")
    binary = (arr > 0).astype(np.uint8) * 255
    buf = io.BytesIO()
    Image.fromarray(binary, mode="L").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def format_segment_response(
    width: int,
    height: int,
    masks: Any,
    scores: Any,
    boxes: Any = None,
    *,
    min_score: float = 0.5,
    max_masks: int = 8,
) -> dict[str, Any]:
    """Convert raw SAM 3 outputs into the KnowinAgent `/v1/segment` JSON payload."""
    entries: list[dict[str, Any]] = []
    if masks is None or scores is None:
        return {"width": width, "height": height, "masks": entries}
    masks_np = masks.detach().cpu().numpy() if hasattr(masks, "detach") else np.asarray(masks)
    scores_np = scores.detach().cpu().numpy() if hasattr(scores, "detach") else np.asarray(scores)
    boxes_np = None
    if boxes is not None:
        boxes_np = boxes.detach().cpu().numpy() if hasattr(boxes, "detach") else np.asarray(boxes)

    scores_flat = np.asarray(scores_np, dtype=float).reshape(-1)
    for idx, score in enumerate(scores_flat):
        if score < min_score or idx >= len(masks_np):
            continue
        mask_2d = np.squeeze(masks_np[idx])
        if mask_2d.shape != (height, width):
            continue
        item: dict[str, Any] = {
            "score": float(score),
            "mask_png_base64": encode_mask_png(mask_2d > 0.5),
        }
        if boxes_np is not None and idx < len(boxes_np):
            item["box_xyxy"] = [float(v) for v in np.asarray(boxes_np[idx]).reshape(-1)[:4]]
        entries.append(item)
    entries.sort(key=lambda item: item["score"], reverse=True)
    return {"width": width, "height": height, "masks": entries[: max(0, int(max_masks))]}


def _load_processor():
    global _PROCESSOR
    if _PROCESSOR is not None:
        return _PROCESSOR
    import torch
    from sam3.model.sam3_image_processor import Sam3Processor
    from sam3.model_builder import build_sam3_image_model

    checkpoint = os.environ.get("SAM3_CHECKPOINT") or None
    kwargs: dict[str, Any] = {}
    if checkpoint:
        kwargs["checkpoint_path"] = checkpoint
        kwargs["load_from_HF"] = False
    model = build_sam3_image_model(**kwargs)
    device = os.environ.get("SAM3_DEVICE", "cuda" if torch.cuda.is_available() else "cpu")
    model = model.to(device).eval()
    _PROCESSOR = Sam3Processor(model)
    return _PROCESSOR


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "loaded": _PROCESSOR is not None}


@app.post("/v1/segment")
async def segment(
    image: UploadFile = File(...),
    text: str = Form(...),
    min_score: float = Form(0.5),
    max_masks: int = Form(8),
) -> dict[str, Any]:
    prompt = text.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="text must be non-empty")
    try:
        raw = await image.read()
        pil = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"invalid image: {exc}") from exc

    width, height = pil.size
    with _LOCK:
        processor = _load_processor()
        state = processor.set_image(pil)
        output = processor.set_text_prompt(state=state, prompt=prompt)
    return format_segment_response(
        width,
        height,
        output.get("masks"),
        output.get("scores"),
        output.get("boxes"),
        min_score=min_score,
        max_masks=max_masks,
    )


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("SAM3_HOST", "127.0.0.1")
    port = int(os.environ.get("SAM3_PORT", "8035"))
    if os.environ.get("SAM3_PRELOAD", "1") == "1":
        _load_processor()
    uvicorn.run(app, host=host, port=port)
