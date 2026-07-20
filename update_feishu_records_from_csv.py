#!/usr/bin/env python3
"""Update existing Feishu Base records from an enriched pipeline CSV.

Records are matched by 姓名 + 论文链接 so the script updates the existing table
instead of appending duplicates.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from feishu_sync import DEFAULT_FIELDS, normalize_cell


CONTACT_PLACEHOLDER = "未找到可靠公开邮箱（已查 Semantic Scholar + PDF 前5页）"


def build_lark_cli_command(args: list[str]) -> list[str]:
    executable = shutil.which("lark-cli.ps1") or shutil.which("lark-cli.cmd") or shutil.which("lark-cli")
    if not executable:
        raise FileNotFoundError("lark-cli was not found on PATH.")
    if executable.lower().endswith(".ps1"):
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", executable, *args]
    return [executable, *args]


def run_json(command_args: list[str]) -> dict[str, Any]:
    result = subprocess.run(
        build_lark_cli_command(command_args),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return json.loads(result.stdout)


def load_csv_rows(input_csv: Path) -> list[dict[str, str]]:
    with input_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def make_key(row: dict[str, Any]) -> tuple[str, str]:
    return (str(row.get("姓名", "")).strip(), str(row.get("论文链接", "")).strip())


def existing_record_map(base_token: str, table_id: str) -> dict[tuple[str, str], str]:
    response = run_json(
        [
            "base",
            "+record-list",
            "--base-token",
            base_token,
            "--table-id",
            table_id,
            "--limit",
            "200",
            "--format",
            "json",
        ]
    )
    data = response["data"]
    fields = data["fields"]
    name_index = fields.index("姓名")
    link_index = fields.index("论文链接")
    mapping: dict[tuple[str, str], str] = {}
    for record_id, values in zip(data["record_id_list"], data["data"]):
        key = (str(values[name_index] or "").strip(), str(values[link_index] or "").strip())
        if key[0] and key[1]:
            mapping[key] = record_id
    return mapping


def build_patch(row: dict[str, str]) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    for field in DEFAULT_FIELDS:
        value = row.get(field, "")
        if field == "联系方式" and not (value or "").strip():
            value = CONTACT_PLACEHOLDER
        patch[field] = normalize_cell(field, value)
    return patch


def update_records(
    input_csv: Path,
    base_token: str,
    table_id: str,
    execute: bool,
    payload_dir: Path,
) -> int:
    rows = load_csv_rows(input_csv)
    records = existing_record_map(base_token, table_id)
    payload_dir.mkdir(parents=True, exist_ok=True)

    updated = 0
    missing: list[tuple[str, str]] = []
    for index, row in enumerate(rows, start=1):
        key = make_key(row)
        record_id = records.get(key)
        if not record_id:
            missing.append(key)
            continue
        payload_path = payload_dir / f"record_update_{index:03d}.json"
        payload_path.write_text(json.dumps(build_patch(row), ensure_ascii=False), encoding="utf-8")
        command = [
            "base",
            "+record-upsert",
            "--base-token",
            base_token,
            "--table-id",
            table_id,
            "--record-id",
            record_id,
            "--json",
            f"@{payload_path.as_posix()}",
            "--format",
            "json",
        ]
        if not execute:
            command.append("--dry-run")
        run_json(command)
        updated += 1

    if missing:
        formatted = ", ".join(f"{name} <{link}>" for name, link in missing)
        raise RuntimeError(f"{len(missing)} CSV rows did not match existing records: {formatted}")
    return updated


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Update Feishu Base records from an enriched pipeline CSV.")
    parser.add_argument("--input-csv", type=Path, required=True)
    parser.add_argument("--base-token", required=True)
    parser.add_argument("--table-id", required=True)
    parser.add_argument("--payload-dir", type=Path, default=Path("pipeline_outputs/feishu_record_updates"))
    parser.add_argument("--execute", action="store_true", help="Actually update records. Default is dry-run.")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    updated = update_records(
        input_csv=args.input_csv,
        base_token=args.base_token,
        table_id=args.table_id,
        execute=args.execute,
        payload_dir=args.payload_dir,
    )
    mode = "updated" if args.execute else "dry-run updated"
    print(json.dumps({"ok": True, "mode": mode, "records": updated}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
