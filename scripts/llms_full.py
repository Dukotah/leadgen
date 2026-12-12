"""Write llms-full.txt: the README and every doc page in one plain-text file.

LLM crawlers that honour the llms.txt convention fetch /llms-full.txt for the whole
corpus in one request. This keeps it an honest concatenation of the files people
read, so there is nothing to maintain by hand.

    python scripts/llms_full.py            # prints to stdout
    python scripts/llms_full.py out.txt    # writes the file
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORDER = [
    "README.md",
    "docs/MCP.md",
    "docs/GUI.md",
    "docs/CRM_HANDOFF.md",
    "docs/COOKBOOK.md",
    "docs/ADD_A_VERTICAL.md",
    "docs/RESPONSIBLE_USE.md",
    "docs/TESTING.md",
    "docs/ROADMAP.md",
    "AGENTS.md",
    "CHANGELOG.md",
]
_HTML = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    # Badges, banners and alignment wrappers mean nothing to a text reader.
    return _HTML.sub("", text).strip() + "\n"


def build(root: Path = ROOT) -> str:
    parts = [
        "# Lead Engine (leadgen): full documentation\n",
        "Source: https://github.com/Dukotah/leadgen  (MIT). Shorter index: llms.txt\n",
    ]
    for rel in ORDER:
        path = root / rel
        if not path.exists():
            continue
        parts.append(
            f"\n\n---\n\n<!-- file: {rel} -->\n\n{_clean(path.read_text(encoding='utf-8'))}"
        )
    return "".join(parts)


def main(argv: list[str]) -> int:
    text = build()
    if len(argv) > 1:
        Path(argv[1]).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
