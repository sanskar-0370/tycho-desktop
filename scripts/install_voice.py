"""Install the local Tycho voice pack once, without downloading on startup."""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from tycho.desktop.audio.voice import MODEL, VOICES

RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
FILES = {
    MODEL: "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    VOICES: "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}


def matches(path: Path, digest: str) -> bool:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == digest


def main() -> None:
    folder = Path(__file__).resolve().parents[1] / "data" / "voice"
    folder.mkdir(exist_ok=True, parents=True)
    for name, digest in FILES.items():
        target = folder / name
        if target.is_file() and matches(target, digest):
            print(f"Verified {name}")
            continue
        print(f"Downloading {name}")
        with NamedTemporaryFile(dir=folder, delete=False) as output:
            temp = Path(output.name)
        try:
            with (
                httpx.stream("GET", f"{RELEASE}/{name}", follow_redirects=True, timeout=90) as r,
                temp.open("wb") as out,
            ):
                r.raise_for_status()
                out.writelines(r.iter_bytes())
            if not matches(temp, digest):
                raise ValueError(f"Unexpected checksum for {name}")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
