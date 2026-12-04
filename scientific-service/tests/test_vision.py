import asyncio
import base64
import hashlib
import io
import unittest
from unittest.mock import patch
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from reportlab.pdfgen import canvas

from scrapetx_science.app import create_app
from scrapetx_science.extract import extract_bundle
from scrapetx_science.figures import classify_figure, render_pdf_figure
from scrapetx_science.limits import ScienceError
from scrapetx_science.molecule import calculate_molecule, compare_molecules
from scrapetx_science.recognizer import decode_image, model_available


def vector_pdf():
    stream = io.BytesIO()
    page = canvas.Canvas(stream, pagesize=(400, 300), invariant=1)
    page.drawString(66, 30, "Figure 1. Line graph of synthetic calibration.")
    page.line(60, 65, 340, 65)
    page.line(60, 65, 60, 245)
    for x, label in ((60, "0"), (200, "5"), (340, "10")):
        page.drawString(x - 4, 52, label)
    for y, label in ((65, "1"), (155, "10"), (245, "100")):
        page.drawRightString(54, y - 4, label)
    page.drawString(172, 75, "Time (s)")
    page.drawString(68, 241, "Response (AU), log scale")
    page.setStrokeColorRGB(.05, .2, .84)
    page.setLineWidth(3)
    path = page.beginPath()
    path.moveTo(60, 65)
    path.lineTo(120, 108)
    path.lineTo(200, 155)
    path.lineTo(340, 245)
    page.drawPath(path)
    page.save()
    return stream.getvalue()


def packet(name, data):
    return {"id": "file-1", "name": name, "data": base64.b64encode(data).decode("ascii")}


class ScientificVisionTest(unittest.TestCase):
    def test_all_caption_categories(self):
        cases = {
            "chemical-structure": "Chemical structure of caffeine",
            "multi-compound": "Chemical structures of caffeine and theobromine",
            "reaction-diagram": "Reaction scheme",
            "line-graph": "Line graph of calibration",
            "bar-chart": "Bar plots of control data",
            "scatter-plot": "Scatterplot of the observations",
            "spectrum": "IR spectrum",
            "chromatogram": "Chromatogram with labeled retention time",
            "microscopy": "Electron microscopy",
            "biological-pathway": "Signaling pathway",
            "other": "An illustration of study flow",
        }
        for expected, caption in cases.items():
            with self.subTest(classification=expected):
                self.assertEqual(classify_figure("Figure 1", caption)["kind"], expected)
                self.assertTrue(classify_figure("Figure 1", caption)["reviewRequired"])

    def test_vector_pdf_region_keeps_digest_and_page_geometry(self):
        content = vector_pdf()
        pdf = packet("calibration.pdf", content)
        result = render_pdf_figure({"files": [pdf], "page": 1, "region": [.1, .1, .9, .8]})
        self.assertEqual(result["location"]["sha256"], hashlib.sha256(content).hexdigest())
        self.assertEqual(result["location"]["bbox"], [40, 30, 360, 240])
        self.assertEqual(result["location"]["page"], 1)
        payload = base64.b64decode(result["asset"]["data"])
        with Image.open(io.BytesIO(payload)) as bitmap:
            self.assertTrue(any(b > 160 and r < 60 for r, _g, b in bitmap.get_flattened_data()))
        self.assertEqual(hashlib.sha256(payload).hexdigest(), result["asset"]["sha256"])
        self.assertEqual(extract_bundle({"files": [pdf]})["figures"][0]["number"], "1")
        with self.assertRaises(ScienceError):
            render_pdf_figure({"files": [pdf], "page": 2, "region": [0, 0, 1, 1]})
        with self.assertRaises(ScienceError):
            render_pdf_figure({"files": [pdf], "page": 1, "region": [0, .8, 1, .1]})

    def test_standalone_published_figure_remains_distinct_from_molecular_validation(self):
        source = Path(__file__).resolve().parents[2] / "fixtures/scientific/vision/methylxanthines-2016-fig1.png"
        data = source.read_bytes()
        result = extract_bundle({"files": [packet(source.name, data)]})
        self.assertEqual(result["format"], "image")
        figure = result["figures"][0]
        bitmap, digest = decode_image(result["assets"][figure["fileId"]]["data"])
        self.assertEqual(result["source"]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(bitmap.size, (1050, 874))
        self.assertEqual(digest, figure["imageDigest"])

    def test_validated_chemical_properties_and_stereochemistry(self):
        shape = calculate_molecule({"smiles": "C[C@H](O)C(=O)O", "details": True})
        self.assertEqual(shape["formula"], "C3H6O3")
        self.assertEqual(shape["connectivitySmiles"], "CC(O)C(=O)O")
        self.assertNotEqual(shape["connectivitySmiles"], shape["isomericSmiles"])
        self.assertEqual(shape["stereochemistry"], {"specified": 1, "unassigned": 0})
        self.assertIn("M  END", shape["molfile"])
        self.assertIn("Carboxylic acid", [item["name"] for item in shape["functionalGroups"]])
        self.assertEqual(calculate_molecule({"smiles": "CC(O)C(=O)O", "details": True})["stereochemistry"]["unassigned"], 1)
        self.assertEqual(compare_molecules({"first": "CCO", "second": "CCO"})["similarity"], 1)
        self.assertLess(compare_molecules({"first": "CCO", "second": "CC(=O)O"})["similarity"], 1)
        for smiles in ("*CC", "C(C)(C)(C)(C)C", "CO>>C", "CC |$R$|"):
            with self.subTest(smiles=smiles), self.assertRaises(ScienceError):
                calculate_molecule({"smiles": smiles, "details": True})

    def test_render_auth_and_recognition_missing_or_malformed(self):
        self.assertFalse(model_available("/not-a-scientific-model"))
        with self.assertRaises(ScienceError):
            decode_image(base64.b64encode(b"not a PNG").decode("ascii"))
        client = TestClient(create_app("s" * 48))
        body = {"files": [packet("real.pdf", vector_pdf())], "page": 1, "region": [0, 0, 1, 1]}
        self.assertEqual(client.post("/v1/render-figure", json=body).status_code, 401)
        self.assertEqual(client.post("/v1/render-figure", json=body, headers={"Authorization": "Bearer " + "s" * 48}).status_code, 200)
        self.assertEqual(client.post("/v1/recognize-figure", json={}, headers={"Authorization": "Bearer " + "s" * 48}).status_code, 503)

    def test_disconnected_processing_budget_terminates_the_child(self):
        class HangingChild:
            returncode = None

            def __init__(self):
                self.finished = asyncio.Event()

            async def communicate(self, _body):
                await self.finished.wait()
                return b"", None

            def kill(self):
                self.returncode = -9
                self.finished.set()

        child = HangingChild()
        with patch("scrapetx_science.app.asyncio.create_subprocess_exec", return_value=child):
            client = TestClient(create_app("s" * 48, processing_timeout=.06))
            result = client.post("/v1/render-figure", json={},
                                 headers={"Authorization": "Bearer " + "s" * 48})
        self.assertEqual(result.status_code, 504)
        self.assertEqual(child.returncode, -9)
