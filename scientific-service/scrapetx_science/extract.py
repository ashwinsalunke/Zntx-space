import base64
import binascii
import csv
import hashlib
import io
import re
from pathlib import PurePosixPath
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from PIL import Image

from . import limits as lim
from .limits import ScienceError, clean
from .measurements import extract_measurements
from .figures import classify_figure, image_asset

EXTENSIONS = {
    ".xml": "jats", ".jats": "jats", ".pdf": "pdf", ".csv": "csv", ".tsv": "csv",
    ".png": "image", ".jpg": "image", ".jpeg": "image",
}
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
CREATIVE_COMMONS = re.compile(
    r"https?://creativecommons\.org/(?:licenses/[a-z-]+/\d+\.\d+|publicdomain/(?:zero|mark)/1\.0)/?\Z",
    re.IGNORECASE,
)
CAPTION = re.compile(r"^(?:fig(?:ure)?\.?)\s+([\d]+[a-z]?)\b[\s:.\-–]*(.*)$", re.I)
HEADING = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:abstract|introduction|background|"
    r"(?:materials and )?methods|results|discussion|conclusions?|limitations|references)$",
    re.I,
)
Image.MAX_IMAGE_PIXELS = lim.MAX_IMAGE_PIXELS
csv.field_size_limit(50_000)


def read_files(files):
    if not isinstance(files, list) or not 1 <= len(files) <= 8:
        raise ScienceError("Supply between one and eight files.")
    decoded = []
    seen = set()
    total = 0
    for file in files:
        if not isinstance(file, dict):
            raise ScienceError("Invalid file metadata.")
        name, identifier, data = file.get("name"), file.get("id"), file.get("data")
        if (not isinstance(name, str) or not 1 <= len(name) <= 160
                or any(c in name for c in ("/", "\\", "\x00")) or not name.isprintable()
                or not isinstance(identifier, str) or not re.fullmatch(r"file-[1-8]", identifier)
                or name.casefold() in seen or identifier in {f["id"] for f in decoded}):
            raise ScienceError("Use distinct, plain file names.")
        kind = EXTENSIONS.get(PurePosixPath(name).suffix.lower())
        if not kind or not isinstance(data, str):
            raise ScienceError("Unsupported scientific file.", 415)
        try:
            raw = base64.b64decode(data, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ScienceError("Invalid file encoding.") from error
        total += len(raw)
        if not raw or total > lim.MAX_FILE_BYTES:
            raise ScienceError("The file bundle exceeds the processing limit.", 413)
        if kind == "pdf" and not raw.startswith(b"%PDF-"):
            raise ScienceError("The uploaded file is not a PDF.", 415)
        if kind == "image":
            image_type = "PNG" if name.lower().endswith(".png") else "JPEG"
            try:
                with Image.open(io.BytesIO(raw), formats=[image_type]) as image:
                    if image.width * image.height > lim.MAX_IMAGE_PIXELS or getattr(image, "is_animated", False):
                        raise ValueError()
                    image.load()
            except (OSError, ValueError, Image.DecompressionBombError) as error:
                raise ScienceError("Choose a valid, single-frame PNG or JPEG below 8 megapixels.", 415) from error
        seen.add(name.casefold())
        decoded.append({"id": identifier, "name": name, "kind": kind, "raw": raw, "sha256": hashlib.sha256(raw).hexdigest()})
    return decoded


def location(file, **where):
    return {"fileId": file["id"], "fileName": file["name"], "sha256": file["sha256"], **where}


class Extraction:
    def __init__(self):
        self.sections = []
        self.tables = []
        self.figures = []
        self.references = []
        self.assets = {}
        self.warnings = []
        self.cells = 0
        self.image_bytes = 0

    def warn(self, message):
        if message not in self.warnings and len(self.warnings) < 48:
            self.warnings.append(message)

    def section(self, title, value, where):
        if not value:
            return
        if len(self.sections) >= lim.MAX_SECTIONS or len(value) > lim.MAX_SECTION_CHARS:
            self.warn("Section coverage was limited by the extraction size cap.")
        if len(self.sections) < lim.MAX_SECTIONS:
            self.sections.append({
                "id": f"section-{len(self.sections) + 1}", "title": clean(title, 220),
                "text": value[:lim.MAX_SECTION_CHARS], "location": where,
            })

    def table(self, label, caption, rows, where, method, headers, *, ambiguous=False, row_numbers=None, cell_boxes=None):
        width = min(max((len(row) for row in rows), default=0), lim.MAX_COLS)
        if not width:
            return
        count = min(len(rows), lim.MAX_ROWS, (lim.MAX_CELLS - self.cells) // width)
        if len(self.tables) >= lim.MAX_TABLES or not count:
            self.warn("Table coverage was limited by the extraction size cap.")
            return
        clipped = count < len(rows) or any(len(row) > width for row in rows)
        irregular = any(len(row) != width for row in rows[:count])
        long_cells = any(len(clean(cell)) > lim.MAX_CELL_CHARS for row in rows[:count] for cell in row[:width])
        if clipped or long_cells:
            self.warn("Some table cells or rows were truncated. Inspect the original table before use.")
        self.cells += count * width
        self.tables.append({
            "id": f"table-{len(self.tables) + 1}",
            "label": clean(label, 180), "caption": clean(caption, 900),
            "rows": [[clean(cell, lim.MAX_CELL_CHARS) for cell in row[:width]] for row in rows[:count]],
            "headerRows": min(count, headers), "location": where, "method": method,
            "ambiguous": ambiguous or irregular or long_cells,
            **({"rowNumbers": row_numbers[:count]} if row_numbers else {}),
            **({"cellBoxes": [row[:width] for row in cell_boxes[:count]]} if cell_boxes else {}),
        })

    def figure(self, label, caption, where, image=None, graphic=None):
        if len(self.figures) >= lim.MAX_FIGURES:
            self.warn("Figure coverage was limited by the extraction size cap.")
            return
        identifier = f"figure-{len(self.figures) + 1}"
        figure = {
            "id": identifier, "label": clean(label, 180), "caption": clean(caption, 1200),
            "location": where, "graphic": clean(graphic, 180), "fileId": None,
            "classification": classify_figure(label, caption),
        }
        if number := CAPTION.fullmatch(figure["label"]):
            figure["number"] = number[1]
        if image is not None:
            asset = None
            try:
                asset = image_asset(image, 1050)
            except ScienceError:
                pass
            if asset and self.image_bytes + len(asset["data"]) <= (lim.MAX_IMAGE_BYTES * 4 // 3):
                self.assets[identifier] = asset
                self.image_bytes += len(asset["data"])
                figure["fileId"] = identifier
                figure["imageDigest"] = asset["sha256"]
            else:
                self.warn("Some figure previews exceeded the image budget. Their source locations are retained.")
        self.figures.append(figure)


def text_of(node):
    return clean("".join(node.itertext())) if node is not None else ""


def jats_license(meta):
    links = set()
    for license_element in meta.findall("./permissions/license"):
        stated = clean(license_element.get(XLINK_HREF) or license_element.get("href"), 400)
        if stated:
            candidates = [stated]
        else:
            candidates = [clean(element.get(XLINK_HREF) or element.get("href"), 400)
                          for element in license_element.iter("ext-link")]
            candidates = [link for link in candidates if CREATIVE_COMMONS.fullmatch(link)]
        for link in candidates:
            if CREATIVE_COMMONS.fullmatch(link):
                link = "https://" + link.split("://", 1)[1].lower().rstrip("/") + "/"
            if re.fullmatch(r"https?://\S+", link, re.IGNORECASE):
                links.add(link)
    # Conflicting license declarations require a human rights check.
    return next(iter(links)) if len(links) == 1 else ""


def jats_document(file, all_files, extraction):
    try:
        article = ElementTree.fromstring(file["raw"], forbid_entities=True, forbid_external=True)
    except (ParseError, DefusedXmlException, ValueError, LookupError) as error:
        raise ScienceError("Choose a readable JATS XML file with no XML entities.") from error
    # Namespaced JATS uses the same element grammar. Retain the graphic XLink attributes.
    for element in article.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if article.tag in {"pmc-articleset", "article-set"} and len(article.findall("./article")) == 1:
        article = article.find("./article")
    if article.tag != "article" or article.find("body") is None:
        raise ScienceError("The JATS file must contain a full article body.")
    meta = article.find("./front/article-meta")
    source = {"title": file["name"], "doi": "", "pmcid": "", "licenseUrl": ""}
    if meta is not None:
        source["title"] = clean(text_of(meta.find("./title-group/article-title")), 320) or file["name"]
        for element in meta.findall("article-id"):
            scheme, identifier = element.get("pub-id-type", "").lower(), text_of(element)
            if scheme == "doi" and re.fullmatch(r"10\.\d{4,9}/\S{1,230}", identifier, re.I):
                source["doi"] = identifier
            if scheme in {"pmc", "pmcid"} and re.fullmatch(r"(?:PMC)?\d{1,12}", identifier, re.I):
                source["pmcid"] = "PMC" + re.sub("^PMC", "", identifier, flags=re.I)
        source["licenseUrl"] = jats_license(meta)
        for n, abstract in enumerate(meta.findall("abstract"), 1):
            extraction.section("Abstract", text_of(abstract), location(file, section=f"Abstract {n}", anchor=clean(abstract.get("id"), 160)))
    body = article.find("body")
    extraction.section("Body", "\n".join(text_of(node) for node in body.findall("p")), location(file, section="Body"))
    for n, section in enumerate(body.iter("sec"), 1):
        title = clean(text_of(section.find("title")), 220) or f"Section {n}"
        paragraphs = "\n".join(text_of(node) for node in section.findall("p"))
        extraction.section(title, paragraphs, location(file, section=title, anchor=clean(section.get("id"), 160)))
    for n, wrap in enumerate(article.iter("table-wrap"), 1):
        for table in wrap.findall("table"):
            rows, headers, ambiguous = [], 0, False
            for group in table:
                if group.tag not in {"thead", "tbody", "tfoot", "tr"}:
                    continue
                for row in ([group] if group.tag == "tr" else group.findall("tr")):
                    cells = [cell for cell in row if cell.tag in {"td", "th"}]
                    if not cells:
                        continue
                    all_header = all(cell.tag == "th" for cell in cells)
                    if group.tag == "tfoot":
                        continue
                    if group.tag == "thead" or (len(rows) == headers and all_header):
                        headers += 1
                    ambiguous |= any(cell.get("rowspan", "1") != "1" or cell.get("colspan", "1") != "1" for cell in cells)
                    rows.append([text_of(cell) for cell in cells])
            label = text_of(wrap.find("label")) or f"Table {n}"
            extraction.table(label, text_of(wrap.find("caption")), rows,
                             location(file, section=label, anchor=clean(wrap.get("id"), 160)), "jats-table", headers, ambiguous=ambiguous)
    named_images = {f["name"]: f for f in all_files if f["kind"] == "image"}
    for n, fig in enumerate(article.iter("fig"), 1):
        label = text_of(fig.find("label")) or f"Figure {n}"
        caption = text_of(fig.find("caption"))
        where = location(file, section=label, anchor=clean(fig.get("id"), 160))
        graphics = list(fig.iter("graphic"))
        if not graphics:
            extraction.figure(label, caption, where)
        for graphic in graphics:
            href = graphic.get(XLINK_HREF) or graphic.get("href") or ""
            # File matches are literal. Hrefs are never followed or resolved on disk.
            supplied = named_images.get(href)
            if supplied:
                with Image.open(io.BytesIO(supplied["raw"]), formats=["PNG", "JPEG"]) as image:
                    extraction.figure(label, caption, {**where, "graphicSource": location(supplied)}, image, href)
            else:
                extraction.figure(label, caption, where, graphic=href)
                extraction.warn("Some JATS graphics were not supplied. Their captions and references are available.")
    for n, reference in enumerate(article.findall("./back/ref-list/ref"), 1):
        if n > 120:
            extraction.warn("The article bibliography was limited to its first 120 entries.")
            break
        doi = next((text_of(entry) for entry in reference.iter("pub-id") if entry.get("pub-id-type") == "doi"), "")
        quote = text_of(reference)
        if quote:
            extraction.references.append({
                "id": f"reference-{n}", "doi": doi, "text": clean(quote, 700),
                "location": location(file, section=f"References · Entry {n}", anchor=clean(reference.get("id"), 160)),
            })
    return source


def dataset(file, extraction):
    lines, rows = [], []
    delimiter = "\t" if file["name"].lower().endswith(".tsv") else ","
    try:
        data = file["raw"].decode("utf-8-sig")
        if any(ord(c) < 32 and c not in "\r\n\t" for c in data):
            raise ValueError()
        reader = csv.reader(io.StringIO(data, newline=""), delimiter=delimiter, strict=True)
        while len(rows) <= lim.MAX_ROWS:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if any(cell.strip() for cell in row):
                lines.append(line)
                rows.append(row)
    except (UnicodeError, csv.Error, ValueError) as error:
        raise ScienceError("Choose a valid UTF-8 CSV or TSV dataset.") from error
    if not rows:
        raise ScienceError("The supplementary dataset does not contain any rows.")
    extraction.table(file["name"], "Supplied supplementary dataset", rows,
                     location(file, line=lines[0]), "supplement-dataset", 1, row_numbers=lines)


def bbox(values):
    return [round(float(value), 2) for value in values]


def line_bbox(lines):
    return bbox([min(p["x0"] for p in lines), min(p["top"] for p in lines),
                 max(p["x1"] for p in lines), max(p["bottom"] for p in lines)])


def pdf_document(file, extraction):
    try:
        import pdfplumber
    except ImportError as error:
        raise ScienceError("PDF processing is unavailable. Install the PDF dependencies or upload JATS XML.", 503) from error
    try:
        with pdfplumber.open(io.BytesIO(file["raw"]), unicode_norm="NFC") as pdf:
            if pdf.doc.encryption is not None:
                raise ScienceError("Encrypted PDFs are not supported. Upload an authorized, unlocked copy.")
            for page_number, page in enumerate(pdf.pages[:lim.MAX_PAGES], 1):
                if page.width > 2400 or page.height > 2400 or len(page.chars) > 90_000:
                    extraction.warn(f"Page {page_number} exceeded the page complexity limit.")
                    continue
                where = location(file, page=page_number)
                lines = page.extract_text_lines(return_chars=False)
                title = f"Page {page_number}"
                block = []
                for line in lines:
                    if HEADING.fullmatch(clean(line["text"])):
                        if block:
                            extraction.section(title, "\n".join(clean(item["text"]) for item in block),
                                               {**where, "section": title, "bbox": line_bbox(block)})
                        title, block = clean(line["text"], 220), []
                    else:
                        block.append(line)
                if block:
                    extraction.section(title, "\n".join(clean(item["text"]) for item in block),
                                       {**where, "section": title, "bbox": line_bbox(block)})
                for table in page.find_tables()[:lim.MAX_TABLES]:
                    extraction.table(f"Table on page {page_number}", "", table.extract(),
                                     {**where, "bbox": bbox(table.bbox)}, "pdf-table", 1,
                                     cell_boxes=[[bbox(cell) if cell else None for cell in row.cells] for row in table.rows])
                pdf_figures(page, page_number, where, lines, extraction)
                page.close()
            if len(pdf.pages) > lim.MAX_PAGES:
                extraction.warn(f"PDF extraction covered the first {lim.MAX_PAGES} pages only.")
    except ScienceError:
        raise
    except Exception as error:
        raise ScienceError("This PDF could not be parsed. Upload an authorized, unlocked copy with selectable text.") from error
    if not extraction.sections:
        extraction.warn("No selectable PDF text was extracted. Scanned pages require OCR.")
    if extraction.tables:
        extraction.warn("PDF table boundaries and headers are layout estimates. Review cells against the original pages.")
    return {"title": file["name"], "doi": "", "pmcid": "", "licenseUrl": ""}


def pdf_figures(page, page_number, where, lines, extraction):
    captions = [
        (line, match) for line in lines
        if (match := CAPTION.fullmatch(clean(line["text"])))
    ]
    used = set()
    for image in page.images:
        if len(extraction.figures) >= lim.MAX_FIGURES:
            extraction.warn("Figure coverage was limited by the extraction size cap.")
            break
        left = max(image["x0"], page.bbox[0])
        top = max(image["top"], page.bbox[1])
        right = min(image["x1"], page.bbox[2])
        bottom = min(image["bottom"], page.bbox[3])
        if right - left < 36 or bottom - top < 36:
            continue
        choices = [
            (line["top"] - bottom, i)
            for i, (line, _) in enumerate(captions)
            if i not in used and -3 <= line["top"] - bottom <= 66 and line["x0"] < right and line["x1"] > left
        ]
        label, caption = f"Embedded image on page {page_number}", ""
        if choices:
            _, i = min(choices)
            used.add(i)
            label, caption = f"Figure {captions[i][1][1]}", captions[i][1][2]
        bounds = (left, top, right, bottom)
        try:
            bitmap = page.crop(bounds).to_image(resolution=80).original
        except Exception:
            bitmap = None
            extraction.warn("Some PDF image regions could not be rendered. Their page locations are available.")
        extraction.figure(label, caption, {**where, "bbox": bbox(bounds)}, bitmap)
    for i, (line, match) in enumerate(captions):
        if i not in used:
            extraction.figure(f"Figure {match[1]}", match[2], {**where, "bbox": line_bbox([line])})


def extract_bundle(payload):
    files = read_files(payload.get("files"))
    groups = {kind: [file for file in files if file["kind"] == kind] for kind in set(EXTENSIONS.values())}
    if len(groups["jats"]) > 1 or len(groups["pdf"]) > 1:
        raise ScienceError("Process one article at a time. An alternate PDF and supplementary files may accompany its JATS XML.")
    extraction = Extraction()
    primary = (groups["jats"] or groups["pdf"] or groups["csv"] or groups["image"])[0]
    for file in groups["csv"]:
        dataset(file, extraction)
    if primary["kind"] == "jats":
        source = jats_document(primary, files, extraction)
        if groups["pdf"]:
            extraction.warn("JATS supplied the article structure. The accompanying PDF is available as an original file.")
    elif primary["kind"] == "pdf":
        source = pdf_document(primary, extraction)
    else:
        source = {"title": primary["name"], "doi": "", "pmcid": "", "licenseUrl": ""}
    # Preserve attached graphics unmatched by JATS and allow standalone image bundles.
    linked = {figure["location"].get("graphicSource", {}).get("fileId") for figure in extraction.figures}
    for file in groups["image"]:
        if file["id"] not in linked:
            with Image.open(io.BytesIO(file["raw"])) as image:
                extraction.figure(file["name"], "", location(file), image)
    measurements, truncated = extract_measurements(extraction.tables)
    if truncated:
        extraction.warn("Only the first 300 candidate measurements are shown.")
    return {
        "version": lim.PARSER_VERSION, "format": primary["kind"],
        "source": {**source, **location(primary)},
        "sections": extraction.sections, "tables": extraction.tables, "figures": extraction.figures,
        "references": extraction.references, "measurements": measurements,
        "warnings": extraction.warnings, "assets": extraction.assets,
    }
