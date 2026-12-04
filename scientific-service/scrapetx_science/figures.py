import base64
import hashlib
import io
import math
import re

from PIL import Image, ImageOps

from .limits import MAX_IMAGE_BYTES, MAX_PAGES, ScienceError, clean


CLASSES = (
    ("reaction-diagram", r"\b(?:reaction (?:scheme|diagram|sequence)|synthetic scheme)\b"),
    ("biological-pathway", r"\b(?:pathway (?:diagram|map)|(?:signaling|signalling|metabolic|biological) pathway)\b"),
    ("chromatogram", r"\b(?:chromatograms?|retention time|chromatographic traces?)\b"),
    ("spectrum", r"\b(?:spectra|spectrum|mass spectral|wavenumber)\b"),
    ("microscopy", r"\b(?:micrographs?|microscopy|microscope images?|confocal images?|TEM images?|SEM images?)\b"),
    ("scatter-plot", r"\b(?:scatter[ -]?plots?|scatter (?:diagram|graph)|scatterplot)\b"),
    ("bar-chart", r"\b(?:bar (?:charts?|plots?|graphs?)|histograms?)\b"),
    ("line-graph", r"\b(?:line (?:charts?|plots?|graphs?)|time[ -]series (?:curves?|plots?))\b"),
    ("multi-compound", r"\b(?:chemical structures of|structures of (?:the )?(?:compounds|molecules)|compound panel|multi-compound)\b"),
    ("chemical-structure", r"\b(?:(?:chemical|molecular|skeletal|2D) structure|structure of (?:the )?compound)\b"),
)
def classify_figure(label, caption):
    text = clean(f"{label} {caption}", 1380)
    for key, pattern in CLASSES:
        if match := re.search(pattern, text, re.I):
            return {"kind": key, "method": "caption-rule", "matchedText": match[0], "reviewRequired": True}
    return {"kind": "other", "method": "unclassified", "matchedText": "", "reviewRequired": True}


def image_asset(image, edge=1400):
    image = ImageOps.exif_transpose(image)
    # Flatten transparency on white before digitizing or recognizing.
    canvas = Image.new("RGB", image.size, "white")
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        canvas.paste(rgba, mask=rgba.getchannel("A"))
    else:
        canvas.paste(image.convert("RGB"))
    for size in [edge, min(edge, 1000), min(edge, 720)]:
        canvas.thumbnail((size, size), Image.Resampling.LANCZOS)
        stream = io.BytesIO()
        canvas.save(stream, "PNG", optimize=True)
        data = stream.getvalue()
        if len(data) <= MAX_IMAGE_BYTES:
            return {
                "mediaType": "image/png", "data": base64.b64encode(data).decode("ascii"),
                "sha256": hashlib.sha256(data).hexdigest(), "width": canvas.width, "height": canvas.height,
            }
    raise ScienceError("The figure exceeds the preview budget.", 413)


def normalized_rect(value):
    if (not isinstance(value, list) or len(value) != 4
            or any(type(x) not in {float, int} or not math.isfinite(x) or not 0 <= x <= 1 for x in value)
            or value[2] - value[0] < 0.01 or value[3] - value[1] < 0.01):
        raise ScienceError("Choose a visible region within the page boundaries.")
    return value


def render_pdf_figure(payload):
    from .extract import bbox, location, read_files
    try:
        import pdfplumber
    except ImportError as error:
        raise ScienceError("Install the PDF dependencies for vector figure rendering.", 503) from error
    files = read_files(payload.get("files"))
    if len(files) != 1 or files[0]["kind"] != "pdf":
        raise ScienceError("Select one authorized PDF.")
    file = files[0]
    page_number = payload.get("page")
    if type(page_number) is not int or not 1 <= page_number <= MAX_PAGES:
        raise ScienceError(f"Choose a page from 1 to {MAX_PAGES}.")
    region = normalized_rect(payload.get("region"))
    try:
        with pdfplumber.open(io.BytesIO(file["raw"]), unicode_norm="NFC") as pdf:
            if pdf.doc.encryption is not None:
                raise ScienceError("Upload an authorized, unlocked PDF.")
            if page_number > len(pdf.pages):
                raise ScienceError("The PDF has no page with that number.")
            page = pdf.pages[page_number - 1]
            if page.width > 2400 or page.height > 2400:
                raise ScienceError("The PDF page exceeds the rendering limit.", 413)
            origin_x, origin_y = page.bbox[:2]
            boundaries = (origin_x + region[0] * page.width, origin_y + region[1] * page.height,
                          origin_x + region[2] * page.width, origin_y + region[3] * page.height)
            width, height = boundaries[2] - boundaries[0], boundaries[3] - boundaries[1]
            # pdfplumber renders the entire page before cropping. Limit both the full raster and crop.
            resolution = min(200, int(72 * 1600 / max(width, height)), int(72 * 2800 / max(page.width, page.height)))
            image = page.crop(boundaries).to_image(resolution=max(1, resolution), antialias=True).original
            asset = image_asset(image)
            return {"asset": asset, "location": location(file, page=page_number, bbox=bbox(boundaries)),
                    "region": region, "pageCount": len(pdf.pages)}
    except ScienceError:
        raise
    except (ValueError, RuntimeError, OSError) as error:
        raise ScienceError("This PDF region could not be rendered.") from error
