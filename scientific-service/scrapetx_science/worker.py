import json
import resource
import sys

from .limits import MAX_REQUEST_BYTES, MAX_RESULT_BYTES, ScienceError


def main():
    # Each job gets an independent process so a disconnected request can stop
    # native PDF or RDKit work. RLIMIT_AS covers Linux container deployments.
    resource.setrlimit(resource.RLIMIT_CPU, (42, 43))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise ScienceError("Scientific request is too large.", 413)
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError()
        if sys.argv[1] == "extract":
            from .extract import extract_bundle
            output = extract_bundle(payload)
        elif sys.argv[1] == "render-figure":
            from .figures import render_pdf_figure
            output = render_pdf_figure(payload)
        elif sys.argv[1] == "compare-molecules":
            from .molecule import compare_molecules
            output = compare_molecules(payload)
        elif sys.argv[1] == "molecule":
            from .molecule import calculate_molecule
            output = calculate_molecule(payload)
        elif sys.argv[1] == "statistics":
            from .statistics_engine import analyze
            output = analyze(payload)
        else:
            raise ValueError()
        encoded = json.dumps({"result": output}, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_RESULT_BYTES:
            raise ScienceError("The extraction exceeded the result limit. Process smaller source files.", 413)
        sys.stdout.buffer.write(encoded)
    except ScienceError as error:
        sys.stdout.write(json.dumps({"status": error.status, "error": str(error)}))
    except (ValueError, UnicodeError, RecursionError):
        sys.stdout.write(json.dumps({"status": 422, "error": "The scientific input could not be validated."}))


if __name__ == "__main__":
    main()
