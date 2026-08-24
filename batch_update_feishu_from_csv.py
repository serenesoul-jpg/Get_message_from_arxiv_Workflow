#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from feishu_sync import DEFAULT_FIELDS, normalize_cell


def chunk_items(items: list[tuple[str, dict[str, Any]]], size: int) -> list[list[tuple[str, dict[str, Any]]]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def lark_command(args: list[str]) -> list[str]:
    executable = shutil.which("lark-cli.ps1") or shutil.which("lark-cli") or shutil.which("lark-cli.cmd")
    if not executable:
        raise FileNotFoundError("lark-cli was not found on PATH")
    if executable.lower().endswith(".ps1"):
        shell = shutil.which("pwsh.exe") or shutil.which("pwsh") or "powershell"
        return [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", executable, *args]
    return [executable, *args]


def run_json(args: list[str]) -> dict[str, Any]:
    result = subprocess.run(lark_command(args), check=False, capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr)
        result.check_returncode()
    return json.loads(result.stdout)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-csv", type=Path, required=True)
    parser.add_argument("--base-token", required=True)
    parser.add_argument("--table-id", required=True)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    existing = run_json([
        "base", "+record-list", "--base-token", args.base_token,
        "--table-id", args.table_id, "--limit", "200", "--format", "json",
    ])
    data = existing["data"]
    fields = data["fields"]
    name_index = fields.index("姓名")
    link_index = fields.index("论文链接")
    record_map = {
        (str(values[name_index] or "").strip(), str(values[link_index] or "").strip()): record_id
        for record_id, values in zip(data["record_id_list"], data["data"])
    }

    with args.input_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    updates: dict[str, dict[str, Any]] = {}
    missing: list[tuple[str, str]] = []
    for row in rows:
        key = ((row.get("姓名") or "").strip(), (row.get("论文链接") or "").strip())
        record_id = record_map.get(key)
        if not record_id:
            missing.append(key)
            continue
        updates[record_id] = {field: normalize_cell(field, row.get(field, "")) for field in DEFAULT_FIELDS}
    if missing:
        raise RuntimeError(f"{len(missing)} rows did not match existing records")

    args.payload.parent.mkdir(parents=True, exist_ok=True)
    responses: list[dict[str, Any]] = []
    for batch_index, batch in enumerate(chunk_items(list(updates.items()), args.batch_size), start=1):
        batch_updates = dict(batch)
        payload_path = args.payload.with_name(f"{args.payload.stem}_{batch_index}{args.payload.suffix}")
        payload_path.write_text(json.dumps({"update_records": batch_updates}, ensure_ascii=False), encoding="utf-8")
        command = [
            "base", "+record-batch-update", "--base-token", args.base_token,
            "--table-id", args.table_id, "--format", "json", "--json", f"@{payload_path.as_posix()}",
        ]
        if not args.execute:
            command.append("--dry-run")
        response = run_json(command)
        responses.append(response)
        print(f"batch {batch_index}: updated={len(batch_updates)}", flush=True)

    print(json.dumps({"ok": True, "mode": "execute" if args.execute else "dry-run", "records": len(updates), "batches": len(responses)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
