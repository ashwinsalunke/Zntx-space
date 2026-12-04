"""Prepare the pinned CC BY 4.0 printed checkpoint from a local ZIP."""
import argparse
import hashlib
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

from scrapetx_science.recognizer import MODEL_DIR, MODEL_URL, model_available

SHA256 = "8ebc7db18fffac7e71a2cf8487708053620d124846bc9502eddac1283b431d2b"
FILES = (
    "assets/tokenizer_SMILES.pkl", "assets/max_length.pkl", "variables/variables.index",
    "variables/variables.data-00000-of-00001", "saved_model.pb",
)


def install(archive, home):
    with archive.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != SHA256:
            raise ValueError("The archive does not match the approved printed DECIMER checkpoint.")
    target = home / MODEL_DIR
    if target.exists():
        raise ValueError("The target already exists. Choose an empty checkpoint directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".decimer-") as work, ZipFile(archive) as source:
        stage = Path(work) / "DECIMER_model"
        stage.mkdir()
        for name in FILES:
            output = stage / name
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as file, source.open("DECIMER_model/" + name) as content:
                shutil.copyfileobj(content, file, length=1024 * 1024)
        (stage / ".model_url").write_text(MODEL_URL)
        stage.rename(target)
    if not model_available(str(home)):
        raise ValueError("The checkpoint could not be prepared.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("home", type=Path)
    args = parser.parse_args()
    install(args.archive.resolve(), args.home.resolve())
    print("Printed DECIMER checkpoint verified and installed.")
