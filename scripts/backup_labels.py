"""Back up or restore manual product labels.

    .venv/bin/python -m scripts.backup_labels export [--databases] [--to DIR_OR_REMOTE:FOLDER]
    .venv/bin/python -m scripts.backup_labels restore FILE [--db PATH]
"""

import argparse
import sys
from pathlib import Path

from app.core.config import settings
from app.services.catalog import CatalogService
from app.services.classification_store import ClassificationService
from app.services.label_backup import LabelExport, database_files, restore_labels, run_backup


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, help="database file (default: the price history database)")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("--to", default=settings.backup_destination, help="directory or rclone remote:folder")
    export.add_argument("--databases", action="store_true", help="also back up the databases")
    restore = commands.add_parser("restore")
    restore.add_argument("file", type=Path, help="an export file (download it first)")
    restore.add_argument("--dry-run", action="store_true", help="count what would change without writing")
    for command in (export, restore):
        command.add_argument("--db", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args()

    catalog = CatalogService(args.db)
    service = ClassificationService(catalog)
    try:
        if args.command == "export":
            if not args.to:
                print("No destination: pass --to or set BACKUP_DESTINATION", file=sys.stderr)
                return 2
            status = run_backup(service, args.to, databases=database_files() if args.databases else ())
            print(status.message)
            return 0 if status.ok else 1
        export_file = LabelExport.model_validate_json(args.file.read_text("utf-8"))
        restored, skipped = restore_labels(service, export_file, args.dry_run)
        verb = "would be applied" if args.dry_run else "applied"
        print(f"{restored} decision(s) {verb}, {skipped} left alone (same or newer already there)")
        return 0
    finally:
        catalog.close()


if __name__ == "__main__":
    sys.exit(main())
