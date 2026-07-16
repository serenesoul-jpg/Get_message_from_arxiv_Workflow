#!/usr/bin/env python3
"""Export author-paper rows flagged as likely Chinese romanized names."""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import datetime
from pathlib import Path


AUTHOR_FILE_PATTERN = "arxiv_cs_ai_recent_authors_*.csv"
DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAMP_RE = re.compile(r"_(?P<date>\d{8})_(?P<time>\d{6})\.csv$")


def parse_bool(value: str) -> bool:
    return value.strip().lower() in {"true", "1", "yes", "y"}


def validate_archive_date(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Date must use YYYY-MM-DD format.") from exc


def infer_archive_date(input_csv: Path, explicit_date: str | None) -> str:
    if explicit_date:
        return explicit_date

    for parent in [input_csv.parent, *input_csv.parents]:
        if DATE_DIR_RE.match(parent.name):
            return parent.name

    stamp_match = STAMP_RE.search(input_csv.name)
    if stamp_match:
        return datetime.strptime(stamp_match.group("date"), "%Y%m%d").strftime("%Y-%m-%d")

    return datetime.now().strftime("%Y-%m-%d")


def find_latest_authors_csv(input_dir: Path, archive_date: str | None) -> Path:
    candidates = list(input_dir.rglob(AUTHOR_FILE_PATTERN))
    if archive_date:
        candidates = [
            path
            for path in candidates
            if archive_date in path.parts
            or archive_date.replace("-", "") in path.name
        ]

    if not candidates:
        date_msg = f" for {archive_date}" if archive_date else ""
        raise FileNotFoundError(f"No {AUTHOR_FILE_PATTERN} files found in {input_dir}{date_msg}.")

    return max(candidates, key=lambda path: path.stat().st_mtime)


def load_flagged_rows(input_csv: Path) -> list[dict[str, str]]:
    with input_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required_fields = {
            "arxiv_id",
            "paper_title",
            "author_name",
            "likely_chinese_name",
            "confidence",
            "reason",
            "abstract_url",
        }
        missing = required_fields - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{input_csv} is missing required field(s): {', '.join(sorted(missing))}")

        rows = []
        for row in reader:
            if not parse_bool(row.get("likely_chinese_name", "")):
                continue

            rows.append(
                {
                    "paper_title": row["paper_title"].strip(),
                    "paper_link": row["abstract_url"].strip(),
                    "abstract": row.get("abstract", "").strip(),
                    "author_name": row["author_name"].strip(),
                    "confidence": row["confidence"].strip(),
                    "reason": row["reason"].strip(),
                }
            )

    return rows


def write_cleaned_csv(output_dir: Path, archive_date: str, rows: list[dict[str, str]]) -> Path:
    dated_output_dir = output_dir / archive_date
    dated_output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_csv = dated_output_dir / f"likely_chinese_authors_{stamp}.csv"

    with output_csv.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "paper_title",
                "paper_link",
                "abstract",
                "author_name",
                "confidence",
                "reason",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    return output_csv


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read arxiv_cs_ai_recent_authors_*.csv, keep rows where "
            "likely_chinese_name=True, and export paper titles, links, abstracts, "
            "and author names."
        )
    )
    parser.add_argument(
        "--input-csv",
        type=Path,
        help="Specific author-level CSV to clean. Default: latest matching file under --input-dir.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory containing scraper outputs. Default: outputs.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("cleaned_outputs"),
        help="Directory for cleaned CSV files. Default: cleaned_outputs.",
    )
    parser.add_argument(
        "--date",
        type=validate_archive_date,
        help=(
            "Archive date in YYYY-MM-DD format. Used to select the input file and "
            "name the output folder."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    input_csv = args.input_csv or find_latest_authors_csv(args.input_dir, args.date)
    if not input_csv.exists():
        print(f"Input CSV does not exist: {input_csv}", file=sys.stderr)
        return 2

    archive_date = infer_archive_date(input_csv, args.date)
    rows = load_flagged_rows(input_csv)
    output_csv = write_cleaned_csv(args.output_dir, archive_date, rows)

    print(f"Input CSV: {input_csv}")
    print(f"Archive date: {archive_date}")
    print(f"Flagged author-paper rows: {len(rows)}")
    print(f"Cleaned CSV: {output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
