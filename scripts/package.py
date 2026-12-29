"""Build the manual installation ZIP and standalone dashboard preview."""

import argparse
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "orion_sleep_local"


def _preview(card: Path) -> str:
    examples = ROOT / "examples"
    html = (examples / "card.html").read_text(encoding="utf-8")
    for script in (card, examples / "curve.js"):
        src = script.relative_to(examples, walk_up=True).as_posix()
        tag = f'<script src="{src}"></script>'
        source = script.read_text(encoding="utf-8")
        if html.count(tag) != 1 or "</script" in source.lower():
            raise SystemExit(f"Cannot inline {src} in examples/card.html")
        html = html.replace(tag, f"<script>\n{source}\n</script>")
    return html


def main(tag: str | None = None) -> None:
    version = json.loads((COMPONENT / "manifest.json").read_bytes())["version"]
    if tag is not None:
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
            raise SystemExit(f"Expected a stable manifest version, got {version}")
        if tag != f"v{version}":
            raise SystemExit(f"Expected release tag v{version}, got {tag}")

    card = COMPONENT / "frontend" / "orion-sleep-card.js"
    html = _preview(card)
    files = [
        *COMPONENT.glob("*.py"),
        *COMPONENT.glob("translations/*.json"),
        card,
        COMPONENT / "brand" / "icon.png",
        COMPONENT / "manifest.json",
        COMPONENT / "icons.json",
        COMPONENT / "services.yaml",
    ]
    members = {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in files}
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    archive = dist / f"{COMPONENT.name}-{version}.zip"
    with ZipFile(archive, "w") as output:
        for name in sorted(members):
            member = ZipInfo(name)  # Fixed ZIP epoch, independent of checkout time.
            member.create_system = 3  # Unix
            member.external_attr = 0o100644 << 16
            output.writestr(member, members[name], compress_type=ZIP_DEFLATED)
    preview = dist / "orion-sleep-preview.html"
    preview.write_text(html, encoding="utf-8", newline="\n")
    print(archive)
    print(preview)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tag", help="Require a stable tag matching the manifest (vX.Y.Z)"
    )
    main(parser.parse_args().tag)
