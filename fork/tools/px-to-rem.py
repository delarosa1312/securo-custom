#!/usr/bin/env python3
"""Move fixed px text sizes in frontend/src to rem so the Text size setting scales them (#146).

text-[Npx] becomes text-[N/16 rem]; anything under 12 px becomes text-xs (0.75rem, the smallest size).
Numeric chart fontSize 9 to 12 becomes '0.75rem'. Idempotent: re-run it after a merge (on a conflict take main's
side of the file, then run it again). Usage: python3 fork/tools/px-to-rem.py [--check]
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src"
TEXT_PX = re.compile(r"text-\[(\d+(?:\.\d+)?)px\]")
FONT_NUM = re.compile(r"fontSize(\s*[:=]\s*\{?\s*)(9|10|11|12)\b(?!\.)(?!px)")
FONT_PX = re.compile(r"fontSize(\s*[:=]\s*\{?\s*)(['\"])(\d+(?:\.\d+)?)px\2")


def rem(n: float) -> str:
    return f"{n / 16:.4f}".rstrip("0").rstrip(".") + "rem"


def text_px(m: re.Match) -> str:
    n = float(m.group(1))
    return "text-xs" if n < 12 else f"text-[{rem(n)}]"


def font_px(m: re.Match) -> str:
    n = float(m.group(3))
    q = m.group(2)
    return f"fontSize{m.group(1)}{q}{rem(max(n, 12))}{q}"


def convert(src: str) -> str:
    src = TEXT_PX.sub(text_px, src)
    src = FONT_PX.sub(font_px, src)
    return FONT_NUM.sub(lambda m: f"fontSize{m.group(1)}'0.75rem'", src)


def main() -> int:
    changed = 0
    for path in sorted(ROOT.rglob("*")):
        if path.suffix not in {".ts", ".tsx", ".css"} or path.name.endswith(".test.tsx") or path.name.endswith(".test.ts"):
            continue
        old = path.read_text()
        new = convert(old)
        if new != old:
            changed += 1
            if "--check" not in sys.argv:
                path.write_text(new)
    print(f"{changed} files {'would change' if '--check' in sys.argv else 'changed'}")
    return 1 if changed and "--check" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
