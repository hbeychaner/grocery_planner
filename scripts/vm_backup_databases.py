"""Copy every SQLite database to a dated folder, keeping the newest seven. Runs on the VM.

    python3 scripts/vm_backup_databases.py DATA_DIR BACKUP_DIR
"""

import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


def main() -> None:
    data, backups = Path(sys.argv[1]), Path(sys.argv[2])
    # "._name.db" files are macOS metadata left by old deploys, not databases
    databases = sorted(p for p in data.glob("*.db") if not p.name.startswith("."))
    if not databases:
        return
    target = backups / f"{datetime.now():%Y%m%d-%H%M%S}"
    target.mkdir(parents=True, exist_ok=True)
    for database in databases:
        source, copy = sqlite3.connect(database), sqlite3.connect(target / database.name)
        source.backup(copy)
        copy.close()
        source.close()
    print(f"Databases backed up to {target}")
    for old in sorted(backups.iterdir(), reverse=True)[7:]:
        shutil.rmtree(old)


if __name__ == "__main__":
    main()
