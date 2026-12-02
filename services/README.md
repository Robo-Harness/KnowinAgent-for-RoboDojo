# Reference Perception Services

These two minimal FastAPI servers implement the HTTP contract documented in
[`docs/perception-services.md`](../docs/perception-services.md) so you can run
KnowinAgent without writing server wrappers from scratch.

Both services can share one GPU.

## 1. SAM 3 segmentation (`POST /v1/segment`, port `8035`)

Install [SAM 3](https://github.com/facebookresearch/sam3) and FastAPI in a GPU virtual environment, obtain the SAM 3 weights, and start:

```bash
pip install fastapi uvicorn python-multipart pillow numpy
CUDA_VISIBLE_DEVICES=0 SAM3_CHECKPOINT=/path/to/sam3.pt \
  python services/sam3_server.py
```

If `SAM3_CHECKPOINT` is omitted, SAM 3 loads its default Hugging Face checkpoint (requires `huggingface-cli login` with granted access).

## 2. MoGe-2 metric point map (`POST /v1/pointcloud`, port `8034`)

Install [MoGe](https://github.com/microsoft/MoGe) and FastAPI in a GPU virtual environment, and start:

```bash
pip install fastapi uvicorn python-multipart pillow numpy huggingface_hub
CUDA_VISIBLE_DEVICES=0 python services/moge2_server.py
```

By default this downloads [`dan-knowin/MoGe2_manipulation_v0.1`](https://huggingface.co/dan-knowin/MoGe2_manipulation_v0.1) (`model.pt`) from Hugging Face. For offline machines, pass `MOGE2_CHECKPOINT=/path/to/model.pt`.

## 3. Point KnowinAgent at the running services

```bash
export KNOWIN_AGENT_START_SERVICES=0
export KNOWIN_AGENT_SAM3_URL=http://127.0.0.1:8035
export KNOWIN_AGENT_DEPTH_URL=http://127.0.0.1:8034
```

Verify both endpoints with any 640x480 PNG image:

```bash
curl -s -F image=@frame.png -F text="red block" -F min_score=0.5 -F max_masks=8 \
  http://127.0.0.1:8035/v1/segment | python3 -m json.tool | head
curl -s -F image=@frame.png -F output_dtype=float32 -F compression=none \
  http://127.0.0.1:8034/v1/pointcloud -o points.npy && python3 -c "import numpy as np; print(np.load('points.npy').shape)"
```
