import base64
import binascii
import hashlib
import io
import json
import math
import os
import resource
import sys
from contextlib import redirect_stdout
from pathlib import Path

from PIL import Image

from .figures import normalized_rect
from .limits import MAX_IMAGE_BYTES, ScienceError

ENGINE = "DECIMER 2.8.1 · printed structures"
MODEL_URL = "https://zenodo.org/record/8300489/files/models.zip"
MODEL_DIR = "DECIMER-V2/DECIMER_model"
MAX_PANELS = 6


def model_available(home):
    if not home or not Path(home).is_absolute():
        return False
    path = Path(home) / MODEL_DIR
    try:
        marker = path / ".model_url"
        return all((path / name).is_file() for name in [
            "saved_model.pb", "assets/tokenizer_SMILES.pkl", "variables/variables.index"
        ]) and marker.is_file() and marker.stat().st_size < 512 and marker.read_text().strip() == MODEL_URL
    except (OSError, UnicodeError):
        return False


def decode_image(encoded):
    if not isinstance(encoded, str) or len(encoded) > MAX_IMAGE_BYTES * 4 // 3 + 8:
        raise ScienceError("Choose a figure within the recognition image limit.", 413)
    try:
        content = base64.b64decode(encoded, validate=True)
        if not content or len(content) > MAX_IMAGE_BYTES:
            raise ValueError()
        with Image.open(io.BytesIO(content), formats=["PNG"]) as image:
            if image.width * image.height > 2_100_000 or getattr(image, "is_animated", False):
                raise ValueError()
            return image.convert("RGB"), hashlib.sha256(content).hexdigest()
    except (ValueError, OSError, binascii.Error, Image.DecompressionBombError) as error:
        raise ScienceError("Supply a valid single-frame rendered figure.", 415) from error


def significant_gaps(projected):
    # Find contiguous empty bands flanked by meaningful content.
    runs = []
    if not projected.any():
        return runs
    used = projected.nonzero()[0]
    for left, right in zip(used[:-1], used[1:]):
        if right - left > max(12, len(projected) * 0.075) and left >= len(projected) * 0.17 and right <= len(projected) * 0.83:
            runs.append((right - left, int((left + right) // 2)))
    return runs


def segment_image(image, mode, regions=None):
    # Only the optional worker requires numpy and OpenCV.
    import cv2
    import numpy as np

    width, height = image.size
    if mode == "manual":
        if not isinstance(regions, list) or not 1 <= len(regions) <= MAX_PANELS:
            raise ScienceError("Supply one to six structure regions.")
        regions = [[round(v * side) for v, side in zip(normalized_rect(region), (width, height, width, height))] for region in regions]
    elif mode in {"single", "panels"}:
        regions = [[0, 0, width, height]]
    else:
        raise ScienceError("Choose a supported segmentation mode.")
    grey = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    ink = (grey < 180).astype(np.uint8)
    def tighten(region):
        x0, y0, x1, y1 = region
        mask = ink[y0:y1, x0:x1]
        points = cv2.findNonZero(mask)
        if points is None or len(points) < 12 or min(mask.shape) < 6:
            return None
        x, y, w, h = cv2.boundingRect(points)
        if w < 6 or h < 6 or w * h < 65:
            return None
        return [x0 + x, y0 + y, x0 + x + w, y0 + y + h]

    output = [box for region in regions if (box := tighten(region))]
    if mode != "panels":
        return output
    blocked = set()
    while len(output) < MAX_PANELS:
        splits = []
        for i, (x0, y0, x1, y1) in enumerate(output):
            if i in blocked:
                continue
            mask = ink[y0:y1, x0:x1]
            for axis in (0, 1):
                occupancy = mask.sum(axis=axis) >= max(2, mask.shape[axis] // 100)
                for length, mid in significant_gaps(occupancy):
                    splits.append((length / len(occupancy), i, axis, mid))
        if not splits:
            break
        _, i, axis, mid = max(splits)
        x0, y0, x1, y1 = output[i]
        candidates = ([x0, y0, x0 + mid, y1], [x0 + mid, y0, x1, y1]) if axis == 0 else (
            [x0, y0, x1, y0 + mid], [x0, y0 + mid, x1, y1])
        children = [box for candidate in candidates if (box := tighten(candidate))]
        if len(children) != 2 or any(min(box[2] - box[0], box[3] - box[1]) < 14 for box in children):
            blocked.add(i)
            continue
        output[i:i+1] = children
        blocked.clear()
    return sorted(output, key=lambda box: (round(box[1] / max(1, height * .18)), box[0]))


def panel_input_bounds(image, bounds):
    """Omit an isolated, short text band below the main drawing when present."""
    import numpy as np

    x0, y0, x1, y1 = bounds
    gray = np.asarray(image.crop(bounds).convert("L"))
    rows = (gray < 180).any(axis=1).nonzero()[0]
    height = y1 - y0
    for last, first in zip(rows[:-1], rows[1:]):
        footer = height - first
        if last > .68 * height and .02 * height <= footer <= .14 * height and first - last >= max(7, .023 * height):
            return [x0, y0, x1, y0 + int(last) + 1]
    return bounds


def recognize(payload, predict=None):
    image, digest = decode_image(payload.get("data"))
    mode = payload.get("segmentation", "single")
    boxes = segment_image(image, mode, payload.get("regions"))
    if not boxes:
        return {"engine": ENGINE, "imageDigest": digest, "segmentation": mode, "candidates": [],
                "warnings": ["No readable structure region was detected. Select a tighter crop or enter a structure manually."]}
    if predict is None:
        if not model_available(os.environ.get("PYSTOW_HOME")):
            raise ScienceError("The approved printed DECIMER checkpoint is unavailable.", 503)
        with redirect_stdout(sys.stderr):
            import tensorflow as tf
            tf.config.set_visible_devices([], "GPU")
            from DECIMER import predict_SMILES
        predict = predict_SMILES
    candidates = []
    for index, box in enumerate(boxes, 1):
        model_bounds = panel_input_bounds(image, box) if mode == "panels" else box
        content = image.crop(model_bounds)
        padded = Image.new("RGB", (content.width + 20, content.height + 20), "white")
        padded.paste(content, (10, 10))
        import numpy as np
        with redirect_stdout(sys.stderr):
            try:
                smiles, token_scores = predict(np.asarray(padded), confidence=True)
            except (TypeError, ValueError, RuntimeError):
                smiles, token_scores = "", []
        scores = [float(score) for _token, score in token_scores if math.isfinite(float(score)) and 0 <= float(score) <= 1]
        candidates.append({
            "label": f"Region {index}", "bounds": box, "inputBounds": model_bounds, "smiles": str(smiles or "")[:1200],
            "meanTokenConfidence": round(sum(scores) / len(scores), 4) if scores else None,
        })
    return {
        "engine": ENGINE, "imageDigest": digest, "segmentation": mode, "candidates": candidates,
        "warnings": (["Whitespace-separated panels may include labels or omit overlapping structures. Review each region."]
                     + (["An isolated lower text band was omitted from one or more recognition crops."]
                        if any(item["inputBounds"] != item["bounds"] for item in candidates) else []))
                    if mode == "panels" else [],
    }


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (75, 77))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (7 * 1024**3, 7 * 1024**3))
    try:
        raw = sys.stdin.buffer.read(1_440_001)
        if len(raw) > 1_440_000:
            raise ScienceError("The recognition request exceeded its byte limit.", 413)
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError()
        sys.stdout.write(json.dumps({"result": recognize(parsed)}, allow_nan=False))
    except ScienceError as error:
        sys.stdout.write(json.dumps({"status": error.status, "error": str(error)}))
    except (ImportError, OSError, TypeError, ValueError, RuntimeError):
        sys.stdout.write(json.dumps({"status": 503, "error": "DECIMER could not load or process this figure in the optional worker."}))


if __name__ == "__main__":
    main()
