#!/usr/bin/env python3
"""Feishu Base write-back helper for pipeline CSV files.

By default this script runs lark-cli with --dry-run. Pass --execute to actually
create records in the target table.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


DEFAULT_FIELDS = [
    "姓名",
    "是否在人脉库",
    "所在机构",
    "论文链接",
    "论文标题",
    "论文摘要",
    "研究方向标签",
    "关键词",
    "联系方式类型",
    "联系方式",
    "学历层次",
    "学历依据",
    "候选分数",
    "候选理由",
    "信息状态",
    "是否需要人工复核",
    "邮件主题",
    "邮件正文",
    "是否发送邮件",
]

SELECT_OPTIONS = {
    "是否在人脉库": {"待查", "是", "否", "不确定"},
    "信息状态": {"待补联系方式", "待确认邮箱归属", "待查人脉库", "可外联", "低置信度跳过"},
    "是否需要人工复核": {"是", "否"},
    "是否发送邮件": {"是", "否"},
}
MULTI_SELECT_FIELDS = {"联系方式类型"}


def normalize_cell(field: str, value: str) -> Any:
    value = (value or "").strip()
    if not value:
        return None
    if field in SELECT_OPTIONS:
        return value if value in SELECT_OPTIONS[field] else None
    if field in MULTI_SELECT_FIELDS:
        values = [part.strip() for part in value.replace("；", ";").split(";") if part.strip()]
        return values or None
    return value


def load_rows(input_csv: Path, fields: list[str]) -> list[list[Any]]:
    with input_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows: list[list[Any]] = []
        for row in reader:
            rows.append([normalize_cell(field, row.get(field, "")) for field in fields])
    return rows


def chunked(rows: list[list[Any]], size: int) -> list[list[list[Any]]]:
    return [rows[index : index + size] for index in range(0, len(rows), size)]


def find_on_path(filename: str) -> str | None:
    found = shutil.which(filename)
    if found:
        return found
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / filename
        if candidate.exists():
            return str(candidate)
    return None


def build_lark_cli_command(args: list[str]) -> list[str]:
    exe_candidates = [
        Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@larksuite" / "cli" / "bin" / "lark-cli.exe",
        Path(os.environ.get("APPDATA", "")) / "npm" / "lark-cli.cmd",
    ]
    executable = None
    for candidate in exe_candidates:
        if candidate and candidate.exists():
            executable = str(candidate)
            break
    if executable is None:
        executable = find_on_path("lark-cli") or find_on_path("lark-cli.cmd") or find_on_path("lark-cli.ps1")
    if not executable:
        raise FileNotFoundError("lark-cli was not found on PATH.")
    if executable.lower().endswith(".ps1"):
        shell = find_on_path("pwsh.exe") or find_on_path("pwsh") or "powershell"
        return [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", executable, *args]
    return [executable, *args]


def build_lark_cli_json_file_command(args: list[str], *, json_flag: str, json_path: Path) -> list[str]:
    # Use the lark-cli file reference form instead of inlining the JSON payload
    # into a PowerShell command line. This avoids Windows command-length limits
    # for large batch payloads.
    return build_lark_cli_command([*args, json_flag, f"@{json_path.as_posix()}"])


def sync_csv_to_feishu(
    input_csv: Path,
    base_token: str,
    table_id: str,
    fields: list[str],
    execute: bool,
    batch_size: int = 5,
) -> None:
    rows = load_rows(input_csv, fields)
    for batch_index, batch in enumerate(chunked(rows, batch_size), start=1):
        payload = json.dumps({"fields": fields, "rows": batch}, ensure_ascii=False)
        payload_path = input_csv.parent / f"feishu_batch_create_payload_{batch_index}.json"
        payload_path.write_text(payload, encoding="utf-8")
        args = [
            "base",
            "+record-batch-create",
            "--base-token",
            base_token,
            "--table-id",
            table_id,
            "--format",
            "json",
        ]
        if not execute:
            args.append("--dry-run")
        command = build_lark_cli_json_file_command(args, json_flag="--json", json_path=payload_path)
        subprocess.run(command, check=True)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write pipeline CSV rows into a Feishu Base table.")
    parser.add_argument("--input-csv", type=Path, required=True)
    parser.add_argument("--base-token", required=True)
    parser.add_argument("--table-id", required=True)
    parser.add_argument(
        "--field",
        action="append",
        dest="fields",
        help="Field to write, in order. Repeat to override the default field list.",
    )
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--execute", action="store_true", help="Actually create records. Default is dry-run.")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    fields = args.fields or DEFAULT_FIELDS
    sync_csv_to_feishu(
        input_csv=args.input_csv,
        base_token=args.base_token,
        table_id=args.table_id,
        fields=fields,
        execute=args.execute,
        batch_size=args.batch_size,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
