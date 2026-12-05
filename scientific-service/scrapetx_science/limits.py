MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 12 * 1024 * 1024
MAX_RESULT_BYTES = 4 * 1024 * 1024
MAX_PAGES = 60
MAX_SECTIONS = 100
MAX_SECTION_CHARS = 3600
MAX_TABLES = 24
MAX_ROWS = 150
MAX_COLS = 22
MAX_CELL_CHARS = 260
MAX_CELLS = 4000
MAX_FIGURES = 24
MAX_IMAGE_BYTES = 975 * 1024
MAX_IMAGE_PIXELS = 8_000_000
MAX_MEASUREMENTS = 300
PARSER_VERSION = "1.0.0"
STATISTICS_VERSION = "1.0.0"


class ScienceError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def clean(text, limit=None):
    # Keep scientific symbols, including the source's original unit spelling.
    value = " ".join("".join(c for c in str(text or "") if c.isprintable() or c.isspace()).split())
    return value[:limit] if limit else value
