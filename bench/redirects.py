"""Replace the built super-local pages with 1-to-1 redirect stubs to red64.io.

Runs after "bench site" (and after the card.png screenshots) in the "Public page" workflow,
only when redirects/enabled exists in the repository. While that file is absent, the workflow
publishes the normal pages, so adding this script changes nothing until the post-launch PR.

For every site/**/index.html:
  - if redirects/redirect-map.json lists it, the stub points to that target;
  - otherwise (a run page added later) the stub points to
    https://red64.io/gpu-vs-api/<folder>/, and to the fallback for any other unknown page.
Data files stay as they are: data/super-local-export*.json, <run>/result.json, and the
card.png pictures, which shared links may still reference.

Usage: python -m bench.redirects [--site site]
"""

import argparse
import html
import json
from pathlib import Path

from bench.paths import ROOT

MAP = ROOT / "redirects" / "redirect-map.json"
TEMPLATE = ROOT / "redirects" / "stub.html"
ENABLED = ROOT / "redirects" / "enabled"
NEW_BASE = "https://red64.io/gpu-vs-api/"


def target_for(relative, mapping):
    if relative in mapping["pages"]:
        return mapping["pages"][relative]
    folder = relative[: -len("index.html")].strip("/")
    if folder and "/" not in folder and folder.startswith(("us-", "fr-", "eu-")):
        return f"{NEW_BASE}{folder}/"
    return mapping.get("fallback", NEW_BASE)


def stub(target):
    return TEMPLATE.read_text(encoding="utf-8").replace("{{TARGET}}", html.escape(target, quote=True))


def apply(site):
    site = Path(site)
    mapping = json.loads(MAP.read_text(encoding="utf-8"))
    written = []
    for page in sorted(site.rglob("index.html")):
        relative = page.relative_to(site).as_posix()
        target = target_for(relative, mapping)
        page.write_text(stub(target), encoding="utf-8")
        written.append((relative, target))
    missing = [p for p in mapping["pages"] if not (site / p).exists()]
    if missing:
        raise SystemExit(f"mapped pages not found in {site}: {missing}")
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", default=str(ROOT / "site"))
    parser.add_argument(
        "--force",
        action="store_true",
        help="write stubs even if redirects/enabled is absent (local check)",
    )
    args = parser.parse_args(argv)
    if not ENABLED.exists() and not args.force:
        print("redirects/enabled is absent: pages left unchanged")
        return
    for relative, target in apply(args.site):
        print(f"{relative} -> {target}")


if __name__ == "__main__":
    main()
