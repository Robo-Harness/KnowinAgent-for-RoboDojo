# Perception services

KnowinAgent reads RGB observations only. Two local HTTP services turn an RGB frame into object masks and metric
depth; the runtime (`knowin_agent/perception/`) combines them with the camera calibration into object positions,
footprints, axes and support planes. Ready-to-run reference FastAPI servers are provided in [`services/sam3_server.py`](../services/sam3_server.py)
and [`services/moge2_server.py`](../services/moge2_server.py) (see [`services/README.md`](../services/README.md)), and any server that
implements the contract below can be used.

| Service | Model | Default URL | Environment variable | Availability |
| --- | --- | --- | --- | --- |
| Segmentation | [SAM 3](https://github.com/facebookresearch/sam3) (text-prompted) | `http://127.0.0.1:8035` | `KNOWIN_AGENT_SAM3_URL` | Obtain SAM 3 and its weights from the official release and serve it with the contract below |
| Point map | [MoGe2_manipulation_v0.1](https://huggingface.co/dan-knowin/MoGe2_manipulation_v0.1), fine-tuned from [MoGe-2](https://github.com/microsoft/MoGe) ViT-L (metric point map) | `http://127.0.0.1:8034` | `KNOWIN_AGENT_DEPTH_URL` | Download the weights from Hugging Face and serve them with the contract below |

## Common rules

- Requests are `POST` with `multipart/form-data`. The image part is named `image`, a PNG of the RGB frame (3 channels,
  8 bit) at the camera's native resolution; RoboDojo cameras are 640x480.
- Responses for a frame must have exactly the frame's width and height; a size mismatch is rejected.
- Errors: any non-2xx status is reported to the agent as a failed measurement with the first 500 bytes of the body.
- Timeouts: 60 s for segmentation, 90 s for the point map. Responses larger than 64 MB are rejected.
- Loopback URLs bypass proxy environment variables.
- `xpolicylab/KnowinAgent/services/start_services.sh` treats a service as ready when `GET /docs` returns 200 (the
  default page of a FastAPI server). Services started elsewhere skip this check with `KNOWIN_AGENT_START_SERVICES=0`.

## Segmentation: `POST /v1/segment`

Request form fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `image` | file, `image/png` | the RGB frame |
| `text` | string | the object description to segment (non-empty) |
| `min_score` | float | drop masks scoring below this (the client sends 0.5 by default) |
| `max_masks` | int | return at most this many masks (the client sends 8 by default) |

Response, `application/json`:

```json
{
  "width": 640,
  "height": 480,
  "masks": [
    {"score": 0.91, "mask_png_base64": "<base64 PNG>", "box_xyxy": [x0, y0, x1, y1]}
  ]
}
```

- `mask_png_base64`: a base64-encoded single-channel (or RGB) PNG of the frame's size; pixels above 127 belong to
  the object.
- `score`: the model's confidence in [0, 1]. `box_xyxy` (pixels) is optional.
- An empty `masks` list means nothing matched. The client sorts by score, applies `min_score` and `max_masks` again,
  so the server may return them in any order.

A SAM 3 wrapper only has to run text-prompted image segmentation on the frame and encode each instance mask this way.

## Point map: `POST /v1/pointcloud`

Request form fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `image` | file, `image/png` | the RGB frame |
| `output_dtype` | string | always `float32` |
| `compression` | string | always `none` |

Response body: one NumPy `.npy` array (as written by `numpy.save`, little-endian `float32`, no pickled objects) of
shape `H x W x 3`: for each pixel, the 3D point in metres in the camera optical frame (x right, y down, z forward).
Pixels without a valid point are `NaN` or have `z <= 0`.

Optional response headers, checked when present:

| Header | Required value |
| --- | --- |
| `X-Pointcloud-Unit` | `metre` |
| `X-Pointcloud-Frame` | `camera_optical` |
| `X-Pointcloud-Compression` | `none` |

The runtime uses only the `z` channel (metric depth along the optical axis) and back-projects it with the simulator
or rig camera intrinsics, so the server's own intrinsics estimate does not have to match. The depth must be metric:
MoGe-2's metric point map is used directly, without rescaling.

### Loading the weights

`model.pt` of MoGe2_manipulation_v0.1 is a MoGe-2 checkpoint (`model_config` and `model` state dict). With the
[MoGe](https://github.com/microsoft/MoGe) package installed:

```python
import torch
from huggingface_hub import hf_hub_download
from moge.model.v2 import MoGeModel

checkpoint = torch.load(hf_hub_download("dan-knowin/MoGe2_manipulation_v0.1", "model.pt"), map_location="cpu",
                        weights_only=True)
model = MoGeModel(**checkpoint["model_config"])
model.load_state_dict(checkpoint["model"], strict=True)
model = model.cuda().eval()
```

A server for `POST /v1/pointcloud` runs `model.infer` on the decoded frame and returns its metric `points`.
`services/start_services.sh` starts it with `bash scripts/start.sh` (environment `GPU`, `PORT`) in
`KNOWIN_AGENT_DEPTH_DIR`.

## Checking a server

The debug evaluation (`EVAL_ENV_TYPE=debug`) and the CPU tests do not call the services. To check a server by hand:

```bash
curl -s -F image=@frame.png -F text="red block" -F min_score=0.5 -F max_masks=8 \
  http://127.0.0.1:8035/v1/segment | python -m json.tool | head
curl -s -F image=@frame.png -F output_dtype=float32 -F compression=none \
  http://127.0.0.1:8034/v1/pointcloud -o points.npy && python -c "import numpy as np; print(np.load('points.npy').shape)"
```
