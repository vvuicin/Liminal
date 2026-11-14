"""Import EVE type/group classifications from an official CCP SDE archive."""
import argparse
import os
from pathlib import Path

import psycopg2

from app.importers.sde_types import (
    iter_type_classifications,
    upsert_type_classifications,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sde-zip", required=True, type=Path)
    parser.add_argument("--source-version", required=True)
    args = parser.parse_args()

    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        count = upsert_type_classifications(
            connection,
            iter_type_classifications(args.sde_zip),
            source_version=args.source_version,
        )
    print(f"Imported {count} EVE type classifications.")


if __name__ == "__main__":
    main()
