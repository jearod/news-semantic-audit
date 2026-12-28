from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


def compute_sha256(file_path: str | Path, chunk_size: int = 8192) -> str:
    sha = hashlib.sha256()
    with Path(file_path).open("rb") as f:
        while chunk := f.read(chunk_size):
            sha.update(chunk)
    return sha.hexdigest()


def write_manifest(
    artifact_path: str | Path,
    manifest_dir: str | Path,
    metadata: dict[str, Any],
) -> Path:
    artifact = Path(artifact_path)
    out_dir = Path(manifest_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "artifact": str(artifact),
        "sha256": compute_sha256(artifact),
        "size_bytes": artifact.stat().st_size,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "metadata": metadata,
    }

    manifest_path = out_dir / f"{artifact.stem}.manifest.json"
    with manifest_path.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    return manifest_path