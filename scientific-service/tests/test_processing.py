import base64
import io
from pathlib import Path
import unittest

from fastapi.testclient import TestClient
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from scrapetx_science.app import create_app
from scrapetx_science.extract import extract_bundle
from scrapetx_science.limits import ScienceError
from scrapetx_science.molecule import calculate_molecule

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "scientific"
TOKEN = "synthetic-test-token-with-at-least-32-characters"


def file(name, raw, n=1):
    return {"id": f"file-{n}", "name": name, "data": base64.b64encode(raw).decode("ascii")}


def image_fixture():
    output = io.BytesIO()
    Image.new("RGB", (80, 60), color="#25998a").save(output, "PNG")
    return output.getvalue()


def pdf_fixture():
    buffer = io.BytesIO()
    pdf = Canvas(buffer, pagesize=(440, 540), invariant=True)
    pdf.drawString(48, 490, "Methods")
    pdf.drawString(48, 470, "A synthetic example.")
    for x in [48, 130, 250]:
        pdf.line(x, 340, x, 419)
    for y in [340, 364, 388, 419]:
        pdf.line(48, y, 250, y)
    for y, label, value in [(400, "Sample", "Mass [mg]"), (373, "A", "15.2"), (350, "B", "16.1")]:
        pdf.drawString(56, y, label)
        pdf.drawString(140, y, value)
    pdf.drawImage(ImageReader(io.BytesIO(image_fixture())), 56, 178, width=100, height=75)
    pdf.drawString(56, 159, "Figure 1. Synthetic optical fixture.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class ScientificExtractionTest(unittest.TestCase):
    def test_jats_license_links_and_conflicting_declarations(self):
        cc_by = '<license><license-p><ext-link xlink:href="http://creativecommons.org/licenses/by/4.0/"/></license-p></license>'
        other = '<license xlink:href="https://creativecommons.org/licenses/by-nc/4.0/"/>'
        for permissions, expected in (
            (cc_by, "https://creativecommons.org/licenses/by/4.0/"),
            (cc_by + other, ""),
            ('<license><ext-link xlink:href="https://example.org/terms"/></license>', ""),
        ):
            with self.subTest(permissions=permissions):
                article = f'<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>' \
                          f'<permissions>{permissions}</permissions></article-meta></front>' \
                          '<body><p>A calibration fixture.</p></body></article>'
                result = extract_bundle({"files": [file("license.xml", article.encode())]})
                self.assertEqual(result["source"]["licenseUrl"], expected)

    def test_jats_preference_and_supplement_provenance(self):
        bundle = {
            "files": [
                file("optical-standards.xml", (FIXTURES / "optical-standards.xml").read_bytes()),
                file("calibration.csv", (FIXTURES / "calibration.csv").read_bytes(), 2),
                file("sample-holder.png", image_fixture(), 3),
                file("alternate.pdf", pdf_fixture(), 4),
            ]
        }
        output = extract_bundle(bundle)
        self.assertEqual(output["format"], "jats")
        self.assertEqual(output["sections"][-1]["location"]["anchor"], "results")
        self.assertEqual(output["references"][0]["location"]["anchor"], "r1")
        self.assertEqual(output["tables"][0]["method"], "supplement-dataset")
        transmission = output["measurements"][0]
        self.assertEqual(transmission["evidence"]["location"]["line"], 2)
        self.assertEqual(transmission["uncertainty"]["lower"], 56)
        self.assertEqual(transmission["conditions"], [{"name": "Wavelength", "value": "450 nm"}])
        absorbance = output["measurements"][4:]
        self.assertEqual(absorbance[0]["unit"], "AU")
        self.assertEqual(absorbance[0]["uncertainty"]["kind"], "sd")
        self.assertEqual(absorbance[0]["evidence"]["location"]["anchor"], "t1")
        self.assertEqual(absorbance[2]["comparator"], "<")
        self.assertEqual(absorbance[3]["verificationStatus"], "needs-review")
        self.assertIsNone(absorbance[3]["unit"])
        figure = output["figures"][0]
        self.assertEqual(figure["location"]["graphicSource"]["fileId"], "file-3")
        png = base64.b64decode(output["assets"][figure["fileId"]]["data"])
        self.assertEqual(Image.open(io.BytesIO(png)).size, (80, 60))

    def test_pdf_tables_figures_and_layout_uncertainty(self):
        output = extract_bundle({"files": [file("fixture.pdf", pdf_fixture())]})
        self.assertEqual(output["format"], "pdf")
        self.assertTrue(any(section["title"] == "Methods" for section in output["sections"]))
        self.assertEqual(output["tables"][0]["rows"][1], ["A", "15.2"])
        measurement = output["measurements"][0]
        self.assertEqual(measurement["value"], 15.2)
        self.assertEqual(measurement["evidence"]["location"]["page"], 1)
        self.assertEqual(len(measurement["evidence"]["location"]["bbox"]), 4)
        self.assertEqual(measurement["verificationStatus"], "needs-review")
        self.assertEqual(output["figures"][0]["caption"], "Synthetic optical fixture.")
        self.assertTrue(output["assets"])

    def test_unsafe_or_mislabeled_input_is_rejected(self):
        for name, raw in [
            ("../fixture.csv", b"metric,value"),
            ("input.pdf", b"plain text"),
            ("input.png", b"plain text"),
            ("input.xml", b'<!DOCTYPE article [<!ENTITY x "invalid">]><article><body><p>&x;</p></body></article>'),
        ]:
            with self.subTest(name=name), self.assertRaises(ScienceError):
                extract_bundle({"files": [file(name, raw)]})

    def test_molecule_coordinates_and_properties_are_repeatable(self):
        first = calculate_molecule({"smiles": "CCO"})
        self.assertEqual(first, calculate_molecule({"smiles": "OCC"}))
        self.assertEqual(first["formula"], "C2H6O")
        self.assertAlmostEqual(first["properties"][0]["value"], 46.069, places=2)
        self.assertIn("<svg", first["svg"])
        with self.assertRaises(ScienceError):
            calculate_molecule({"smiles": "invalid"})

    def test_summary_molecule_has_the_exact_graph_identity(self):
        caffeine = calculate_molecule({"smiles": "CN1C=NC2=C1C(=O)N(C(=O)N2C)C", "details": False})
        theobromine = calculate_molecule({"smiles": "CN1C=NC2=C1C(=O)NC(=O)N2C"})
        self.assertEqual((caffeine["formula"], caffeine["inchiKey"]), ("C8H10N4O2", "RYYVLZVUVIJVGH-UHFFFAOYSA-N"))
        self.assertEqual((theobromine["formula"], theobromine["inchiKey"]), ("C7H8N4O2", "YAPQBXQYLJRXSA-UHFFFAOYSA-N"))

    def test_stereoisomers_retain_identity_and_report_the_same_formula(self):
        first = calculate_molecule({"smiles": "C[C@H](O)C(=O)O"})
        second = calculate_molecule({"smiles": "C[C@@H](O)C(=O)O"})
        self.assertEqual(first["formula"], "C3H6O3")
        self.assertEqual(first["formula"], second["formula"])
        self.assertNotEqual(first["canonicalSmiles"], second["canonicalSmiles"])
        self.assertNotEqual(first["inchiKey"], second["inchiKey"])
        self.assertEqual(first, calculate_molecule({"smiles": first["canonicalSmiles"]}))
        self.assertAlmostEqual(first["properties"][0]["value"], 90.078, places=2)

    def test_hand_labeled_measurements_and_missing_values(self):
        from benchmark import run_benchmark
        result = run_benchmark(repeats=1)
        self.assertEqual(result["precision"], 1)
        self.assertEqual(result["recall"], 1)
        self.assertEqual(result["numericMatched"], result["expected"])
        self.assertEqual(result["locatorMatched"], result["expected"])
        self.assertEqual(result["missingHandled"], result["missingExpected"])

    def test_private_service_authentication_and_worker(self):
        client = TestClient(create_app(TOKEN))
        self.assertEqual(client.get("/v1/health").status_code, 401)
        headers = {"Authorization": "Bearer " + TOKEN}
        self.assertTrue(client.get("/v1/health", headers=headers).json()["jats"])
        files = [file("calibration.csv", (FIXTURES / "calibration.csv").read_bytes())]
        response = client.post("/v1/extract", headers=headers, json={"files": files})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["measurements"]), 4)
        self.assertEqual(client.post("/v1/molecule", headers=headers, json={"smiles": "invalid"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
