"""Compare CPU recognition with hand-annotated regions and reference structures."""
import json
import os
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
from rdkit import Chem, rdBase
from rdkit.Chem import Draw

from scrapetx_science.figures import image_asset
from scrapetx_science.recognizer import model_available

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures/scientific/vision"
LICENSED = [
    ("Caffeine", "RYYVLZVUVIJVGH-UHFFFAOYSA-N", [0.01, 0.01, 0.45, 0.46]),
    ("Theobromine", "YAPQBXQYLJRXSA-UHFFFAOYSA-N", [.57, .01, .985, .46]),
    ("Theophylline", "ZFXYFBGIUFBOJW-UHFFFAOYSA-N", [.01, .53, .405, .98]),
    ("Paraxanthine", "QUNWUDVFRNGTCO-UHFFFAOYSA-N", [.54, .53, .987, .97]),
]


def synthetic():
    # The left fixture includes an explicitly assigned stereocenter.
    values = ["C[C@H](O)C(=O)O", "CC(=O)Oc1ccccc1C(=O)O"]
    canvas = Image.new("RGB", (820, 350), "white")
    expected = []
    for idx, value in enumerate(values):
        mol = Chem.MolFromSmiles(value)
        pic = Draw.MolToImage(mol, size=(342, 300))
        offset = (25 + 430 * idx, 25)
        canvas.paste(pic, offset)
        # Independent source bounds come from the fixture renderer's ink extents.
        import PIL.ImageChops
        ink = PIL.ImageChops.difference(pic.convert("RGB"), Image.new("RGB", pic.size, "white")).getbbox()
        bounds = [(ink[i] + offset[i % 2]) / canvas.size[i % 2] for i in range(4)]
        expected.append(("Lactic acid" if idx == 0 else "Aspirin", Chem.MolToInchiKey(mol), bounds))
    return canvas, expected


def metrics(label, image, references, python, home, segmentation="panels", regions=None):
    asset = image_asset(image)
    start = time.perf_counter()
    request = {"data": asset["data"], "segmentation": segmentation, "regions": regions}
    run = subprocess.run([str(python), "-m", "scrapetx_science.recognizer"], input=json.dumps(request),
        env={**os.environ, "PYSTOW_HOME": home, "CUDA_VISIBLE_DEVICES": "-1", "TF_CPP_MIN_LOG_LEVEL": "3",
             "TF_NUM_INTRAOP_THREADS": "2", "TF_NUM_INTEROP_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
        text=True, capture_output=True, timeout=88, check=True)
    response = json.loads(run.stdout)
    if "result" not in response:
        raise RuntimeError(response.get("error", "DECIMER failed"))
    result = response["result"]["candidates"]
    elapsed = time.perf_counter() - start
    width, height = asset["width"], asset["height"]

    def quality(candidate, reference):
        a = [candidate["bounds"][i] / [width, height][i % 2] for i in range(4)]
        b = reference[2]
        common = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
        union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - common
        return common / union

    left = list(range(len(result)))
    matches = []
    for ref in references:
        best = max(left, key=lambda i: quality(result[i], ref)) if left else None
        iou = quality(result[best], ref) if best is not None else 0
        key = ""
        if best is not None and iou >= .5:
            left.remove(best)
            with rdBase.BlockLogs():
                mol = Chem.MolFromSmiles(result[best]["smiles"])
                key = Chem.MolToInchiKey(mol) if mol is not None else ""
        matches.append({"name": ref[0], "iou": round(iou, 3), "exact": key == ref[1], "valid": bool(key),
            "connectivity": key.split("-")[0] == ref[1].split("-")[0],
            "stereoScored": label == "synthetic" and ref[0] == "Lactic acid"})
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return {"dataset": label, "mode": segmentation, "regions": len(result), "expectedRegions": len(references),
        "regionsMatchedAtIou50": sum(item["iou"] >= .5 for item in matches), "meanIoU": round(statistics.mean(item["iou"] for item in matches), 3),
        "exactInchiKey": sum(item["exact"] for item in matches), "connectivityMatches": sum(item["connectivity"] for item in matches),
        "stereoExact": sum(item["exact"] for item in matches if item["stereoScored"]),
        "stereoExpected": sum(item["stereoScored"] for item in matches),
        "wallSecondsIncludingModelLoad": round(elapsed, 3), "peakChildRSSBytes": rss, "cases": matches}


def main():
    home = os.environ.get("SCIENTIFIC_RECOGNITION_HOME", "")
    python = os.environ.get("SCIENTIFIC_RECOGNITION_PYTHON", "")
    if not model_available(home) or not python:
        raise SystemExit("Set the optional worker interpreter and the installed approved checkpoint directory.")
    cases = [("synthetic", *synthetic(), "panels", None)]
    with Image.open(FIXTURES / "methylxanthines-2016-fig1.png") as figure:
        cases.append(("licensed publication", figure.copy(), LICENSED, "panels", None))
        cases.append(("licensed publication · label-free crops", figure.copy(), LICENSED, "manual",
            [[.005, .005, .462, .416], [.57, .005, .99, .418], [.005, .522, .42, .925], [.54, .523, .995, .891]]))
    for name, figure, expected, mode, regions in cases:
        print(json.dumps(metrics(name, figure, expected, python, home, mode, regions), indent=2), flush=True)


if __name__ == "__main__":
    main()
