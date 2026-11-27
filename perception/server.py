"""GPU perception server: one camera image + a task -> grasp point (GraspMolmo) and object mask (SAM2).

Run:  .venv/bin/uvicorn server:app --host 0.0.0.0 --port 8800   (from this folder)
Call: curl -F image=@frame.jpg -F task="pick up the red cup" http://<host>:8800/perceive

No authentication: run it only on the hackathon's private link (direct cable or travel router).
"""

import base64
import io
import re
import time
from contextlib import asynccontextmanager
from unittest.mock import patch
from pathlib import Path

import numpy as np
import torch
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image, ImageDraw
from sam2.sam2_image_predictor import SAM2ImagePredictor
from transformers import AutoModelForCausalLM, AutoProcessor, GenerationConfig
from transformers.dynamic_module_utils import get_imports

REVISIONS = dict(
    line.strip().split("=", 1)
    for line in (Path(__file__).parent / "MODEL_REVISIONS.txt").read_text().split()
)
GRASPMOLMO = ("allenai/GraspMolmo", REVISIONS["GraspMolmo"])
SAM2 = ("facebook/sam2.1-hiera-small", REVISIONS["SAM2.1-small"])
POINT_PATTERN = re.compile(r'<point x="([\d.]+)" y="([\d.]+)"')
MAX_IMAGE_BYTES = 20 * 1024 * 1024
# GraspMolmo recompiles for every new input size (~35 s each on an H200), so it always sees this size.
# shortcut: squashes frames that are not 4:3; match the camera's aspect here if grasp points drift.
GRASP_INPUT_SIZE = (640, 480)

models: dict = {}


def parse_point(text: str, width: int, height: int) -> tuple[float, float] | None:
    """GraspMolmo answers with x, y in percent of the image; return pixels, or None if it gave no point."""
    match = POINT_PATTERN.search(text)
    if match is None:
        return None
    x_pct, y_pct = float(match.group(1)), float(match.group(2))
    return x_pct / 100 * width, y_pct / 100 * height


def mask_png_base64(mask: np.ndarray) -> str:
    buffer = io.BytesIO()
    Image.fromarray(mask.astype(np.uint8) * 255).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def overlay_jpeg_base64(frame: Image.Image, point: tuple[float, float], mask: np.ndarray) -> str:
    """The frame with the object tinted green and the grasp point circled red, for a vision model to read."""
    tinted = Image.blend(frame, Image.new("RGB", frame.size, (0, 255, 0)), 0.4)
    overlay = Image.composite(tinted, frame, Image.fromarray(mask))
    x, y = point
    radius = max(6, frame.width // 60)
    ImageDraw.Draw(overlay).ellipse((x - radius, y - radius, x + radius, y + radius), outline="red", width=3)
    buffer = io.BytesIO()
    overlay.save(buffer, format="JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


def predict_grasp_text(image: Image.Image, task: str) -> str:
    processor, model = models["processor"], models["graspmolmo"]
    prompt = f"Point to the grasp that would accomplish the following task: {task}"
    # The answer is in percent of the image, so it maps back to the original frame exactly.
    inputs = processor.process(images=image.resize(GRASP_INPUT_SIZE), text=prompt, return_tensors="pt")
    inputs = {k: v.to(model.device).unsqueeze(0) for k, v in inputs.items()}
    inputs["images"] = inputs["images"].to(torch.bfloat16)
    with torch.autocast("cuda", dtype=torch.bfloat16):
        output = model.generate_from_batch(
            inputs,
            GenerationConfig(max_new_tokens=256, stop_strings="<|endoftext|>"),
            tokenizer=processor.tokenizer,
        )
    generated = output[0, inputs["input_ids"].size(1) :]
    return processor.tokenizer.decode(generated, skip_special_tokens=True)


def segment_at(image: Image.Image, x: float, y: float) -> np.ndarray:
    predictor: SAM2ImagePredictor = models["sam2"]
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        predictor.set_image(np.asarray(image))
        masks, _, _ = predictor.predict(
            point_coords=np.array([[x, y]]), point_labels=np.array([1]), multimask_output=False
        )
    return masks[0] > 0


def describe_mask(mask: np.ndarray) -> dict:
    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return {"area_px": 0, "bbox_xyxy": None, "png_base64": None}
    return {
        "area_px": int(xs.size),
        "bbox_xyxy": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
        "png_base64": mask_png_base64(mask),
    }


def imports_without_tensorflow(filename: str) -> list[str]:
    # Molmo's preprocessing imports tensorflow only for resize_method="tensorflow"; the default is torch-bilinear.
    return [name for name in get_imports(filename) if name != "tensorflow"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    with patch("transformers.dynamic_module_utils.get_imports", imports_without_tensorflow):
        load_models()
    warm_up()
    yield
    models.clear()


def load_models() -> None:
    name, revision = GRASPMOLMO
    models["processor"] = AutoProcessor.from_pretrained(
        name, revision=revision, trust_remote_code=True, torch_dtype="auto", device_map="cuda"
    )
    models["graspmolmo"] = AutoModelForCausalLM.from_pretrained(
        name, revision=revision, trust_remote_code=True, torch_dtype=torch.bfloat16, device_map="cuda"
    )
    models["sam2"] = SAM2ImagePredictor.from_pretrained(SAM2[0], revision=SAM2[1], device="cuda")


def warm_up() -> None:
    # The first generate call compiles kernels (~35 s on an H200); pay it at startup, not on the first request.
    blank = Image.new("RGB", GRASP_INPUT_SIZE, "gray")
    predict_grasp_text(blank, "Pick up the object.")
    segment_at(blank, 320, 240)


app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {"ok": bool(models), "gpu": torch.cuda.get_device_name(0), "models": REVISIONS}


@app.post("/perceive")
def perceive(image: UploadFile = File(...), task: str = Form(...)) -> dict:
    raw = image.file.read(MAX_IMAGE_BYTES + 1)
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "image larger than 20 MB")
    try:
        frame = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as error:
        raise HTTPException(400, f"not an image: {error}") from error

    started = time.perf_counter()
    text = predict_grasp_text(frame, task)
    after_grasp = time.perf_counter()
    point = parse_point(text, frame.width, frame.height)
    mask = segment_at(frame, *point) if point else None
    torch.cuda.synchronize()
    finished = time.perf_counter()

    return {
        "image_size": [frame.width, frame.height],
        "grasp_point_px": [round(point[0], 1), round(point[1], 1)] if point else None,
        "grasp_text": text,
        "mask": describe_mask(mask) if mask is not None else None,
        "overlay_jpeg_base64": overlay_jpeg_base64(frame, point, mask) if point else None,
        "timings_ms": {
            "graspmolmo": round((after_grasp - started) * 1000, 1),
            "sam2": round((finished - after_grasp) * 1000, 1),
            "total": round((finished - started) * 1000, 1),
        },
    }
