"""Fill README.md's generated blocks: the sample output, the Mermaid graph and the planted list."""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

from pipetriage.cli import main
from pipetriage.graph import mermaid
from pipetriage.sample import DECOYS, EXPECTED, VICTIMS

ROOT = Path(__file__).resolve().parents[1]


def sample_output() -> str:
    out = io.StringIO()
    main(["demo"], stdout=out)
    return out.getvalue()


def planted() -> str:
    return "\n".join(
        f"{n}. `{node}` ({cat}): {why}." for n, (node, cat, why) in enumerate(EXPECTED, 1)
    )


def victims() -> str:
    return ", ".join(f"`{v}`" for v in VICTIMS)


def decoys() -> str:
    return "\n".join(f"- {d}" for d in DECOYS)


def update(readme: str) -> str:
    def block(name: str, lang: str, body: str, text: str) -> str:
        pat = re.compile(
            rf"(<!-- {name}:start -->\n```{lang}\n).*?(```\n<!-- {name}:end -->)", re.S
        )
        return pat.sub(lambda m: m.group(1) + body + m.group(2), text)

    readme = block("sample-output", "text", sample_output(), readme)
    return block("graph", "mermaid", mermaid().rstrip("\n") + "\n", readme)


def render(template: str) -> str:
    text = (
        template.replace("@@PLANTED@@", planted())
        .replace("@@VICTIMS@@", victims())
        .replace("@@DECOYS@@", decoys())
    )
    return update(text)


if __name__ == "__main__":
    path = ROOT / "README.md"
    if len(sys.argv) > 1 and sys.argv[1] == "--from-template":
        tmpl = ROOT / "README.tmpl.md"
        path.write_text(render(tmpl.read_text(encoding="utf-8")), encoding="utf-8")
        tmpl.unlink()
    else:
        path.write_text(update(path.read_text(encoding="utf-8")), encoding="utf-8")
    print("wrote README.md")
