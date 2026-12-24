"""Apply an uploaded .env on top of the VM's, without losing settings only the VM has.

    python3 scripts/vm_merge_env.py UPLOADED CURRENT

A value in the upload wins unless it is empty. The previous file is kept as ``CURRENT.bak``.
"""

import shutil
import sys
from pathlib import Path


def _key(line: str) -> str:
    stripped = line.strip()
    return "" if stripped.startswith("#") or "=" not in stripped else stripped.split("=", 1)[0].strip()


def merge(uploaded: str, current: str) -> str:
    new = {_key(line): line for line in uploaded.splitlines() if _key(line)}
    lines, seen = [], set()
    for line in current.splitlines():
        key = _key(line)
        if key in new and new[key].split("=", 1)[1].strip().strip("\"'"):
            line = new[key]
        seen.add(key)
        lines.append(line)
    lines += [line for key, line in new.items() if key not in seen]
    return "\n".join(lines) + "\n"


def main() -> None:
    uploaded, current = Path(sys.argv[1]), Path(sys.argv[2])
    existing = current.read_text(encoding="utf-8") if current.exists() else ""
    if existing:
        shutil.copy2(current, current.with_name(current.name + ".bak"))
    current.write_text(merge(uploaded.read_text(encoding="utf-8"), existing), encoding="utf-8")
    uploaded.unlink()


if __name__ == "__main__":
    main()
