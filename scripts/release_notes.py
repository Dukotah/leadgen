"""
Print the CHANGELOG.md section for a version, for use as GitHub release notes.

    python scripts/release_notes.py CHANGELOG.md v1.3.0

Finds the "## [1.3.0]" heading (the leading "v" is optional) and prints everything
up to the next "## [" heading, with a download/verify footer. Exits 1 if the
version has no section, so a release cannot ship with empty notes.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FOOTER = """
---

### Download and verify

Grab `LeadEngine-windows.exe`, `LeadEngine-macos` or `LeadEngine-linux` below
(unsigned: Windows SmartScreen / macOS Gatekeeper will ask once). Verify before
running:

```bash
sha256sum -c SHA256SUMS.txt --ignore-missing
gh attestation verify LeadEngine-linux --repo Dukotah/leadgen
```

Or from source: `pipx install "leadgen[gui,mcp] @ git+https://github.com/Dukotah/leadgen@{tag}"`.
"""


def section(text: str, version: str) -> str | None:
    version = version.lstrip("v")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    return m.group(1).strip() if m else None


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    body = section(Path(argv[1]).read_text(encoding="utf-8"), argv[2])
    if not body:
        print(f"no CHANGELOG section for {argv[2]}", file=sys.stderr)
        return 1
    print(body + "\n" + FOOTER.format(tag="v" + argv[2].lstrip("v")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
