import json
from pathlib import Path
import zipfile

ROOT = Path.cwd()
EXPECTED_FILES = [
    "01_SPECIFICATION/geometry.json",
    "01_SPECIFICATION/unicode_inventory.json",
    "01_SPECIFICATION/typography_rules.md",
    "03_GEOMETRY/circles.svg",
    "03_GEOMETRY/curves.svg",
    "03_GEOMETRY/shirorekha.svg",
    "03_GEOMETRY/construction_grid.svg",
    "04_SPACING/metrics.json",
    "04_SPACING/anchors.json",
    "05_VALIDATION/unicode_tests.py",
    "05_VALIDATION/geometry_tests.py",
    "05_VALIDATION/visual_tests.py",
    "06_RELEASE/Devalipi-Regular.svg",
    "06_RELEASE/Devalipi-Regular.ttf",
    "06_RELEASE/Devalipi-Regular.otf",
]
EXPECTED_DIRS = [
    "02_GLYPHS/vowels",
    "02_GLYPHS/consonants",
    "02_GLYPHS/matras",
    "02_GLYPHS/conjuncts",
    "02_GLYPHS/punctuation",
]

def main():
    manifest = {"files": [], "missing": [], "dirs_missing": []}

    for d in EXPECTED_DIRS:
        if not (ROOT / d).is_dir():
            manifest["dirs_missing"].append(d)

    for rel in EXPECTED_FILES:
        p = ROOT / rel
        if p.exists():
            entry = {"path": rel, "bytes": p.stat().st_size}
            if p.suffix == ".json":
                try:
                    json.loads(p.read_text(encoding="utf-8"))
                    entry["json_valid"] = True
                except Exception as exc:
                    entry["json_valid"] = False
                    entry["json_error"] = str(exc)
            manifest["files"].append(entry)
        else:
            manifest["missing"].append(rel)

    release_dir = ROOT / "06_RELEASE"
    release_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = release_dir / "build_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    out_zip = release_dir / "DEVALIPI-bundle.zip"
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in manifest["files"]:
            zf.write(ROOT / item["path"], arcname=item["path"])
        zf.write(manifest_path, arcname="build_manifest.json")

    print(f"Found {len(manifest['files'])} files, missing {len(manifest['missing'])}.")
    print(f"Bundle written to {out_zip}")

if __name__ == "__main__":
    main()
