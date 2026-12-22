#!/usr/bin/env bash
# Build the frontend locally. Azure's Python build installs requirements.txt.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
npm --prefix frontend run build
mkdir -p .local
python3 - <<'PY'
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

files = [Path(name) for name in (
    "alembic.ini", "requirements.txt", "scripts/start-hosted.sh", "scripts/seed_tags.py",
)]
for root in ("app", "alembic"):
    files.extend(Path(root).rglob("*.py"))
dist = Path("frontend/dist")
files.extend(p for p in dist.rglob("*") if p.is_file())
if dist / "index.html" not in files:
    raise SystemExit("Missing frontend/dist/index.html")
output = Path(".local/myuni-azure.zip")
with ZipFile(output.with_suffix(".tmp"), "w", ZIP_DEFLATED) as archive:
    for path in sorted(files):
        if path.is_symlink() or any(part.startswith(".") for part in path.parts):
            raise SystemExit(f"Unexpected deployment file: {path}")
        archive.write(path)
output.with_suffix(".tmp").replace(output)
print(f"{output}: {len(files)} files")
PY
