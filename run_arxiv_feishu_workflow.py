#!/usr/bin/env python3
"""One-command arXiv outreach workflow for Feishu Base.

This script orchestrates the existing scraper, enrichment pipeline, and Feishu
sync helper. It intentionally keeps the business logic in those modules.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from feishu_sync import DEFAULT_FIELDS, sync_csv_to_feishu


CONTACT_PLACEHOLDER = "未找到可靠公开邮箱（已查 Semantic Scholar + PDF 前5页）"
BASE_TOKEN = "I6GUb2eT4aRPHrsYxqzcl7r3npf"


FIELD_DEFINITIONS = [
    {"name": "姓名", "type": "text"},
    {"name": "是否在人脉库", "type": "select", "options": [{"name": "待查"}, {"name": "是"}, {"name": "否"}, {"name": "不确定"}]},
    {"name": "所在机构", "type": "text"},
    {"name": "论文链接", "type": "text"},
    {"name": "论文标题", "type": "text"},
    {"name": "论文摘要", "type": "text"},
    {"name": "研究方向标签", "type": "text"},
    {"name": "关键词", "type": "text"},
    {
        "name": "联系方式类型",
        "type": "select",
        "multiple": True,
        "options": [{"name": "邮箱"}, {"name": "微信"}, {"name": "领英"}, {"name": "未找到"}],
    },
    {"name": "联系方式", "type": "text"},
    {"name": "学历层次", "type": "text"},
    {"name": "学历依据", "type": "text"},
    {"name": "候选分数", "type": "text"},
    {"name": "候选理由", "type": "text"},
    {
        "name": "信息状态",
        "type": "select",
        "options": [
            {"name": "待补联系方式"},
            {"name": "待确认邮箱归属"},
            {"name": "待查人脉库"},
            {"name": "可外联"},
            {"name": "低置信度跳过"},
        ],
    },
    {"name": "是否需要人工复核", "type": "select", "options": [{"name": "是"}, {"name": "否"}]},
    {"name": "邮件主题", "type": "text"},
    {"name": "邮件正文", "type": "text"},
    {"name": "是否发送邮件", "type": "select", "options": [{"name": "是"}, {"name": "否"}]},
]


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
    executable = find_on_path("lark-cli") or find_on_path("lark-cli.cmd") or find_on_path("lark-cli.ps1")
    if not executable:
        raise FileNotFoundError("lark-cli was not found on PATH.")
    if executable.lower().endswith(".ps1"):
        shell = find_on_path("pwsh.exe") or find_on_path("pwsh") or "powershell"
        return [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", executable, *args]
    return [executable, *args]


def run(command: list[str], *, capture_json: bool = False) -> dict[str, Any] | None:
    print("+ " + " ".join(command), flush=True)
    result = subprocess.run(
        command,
        check=True,
        capture_output=capture_json,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if capture_json:
        return json.loads(result.stdout)
    return None


def run_lark(args: list[str], *, capture_json: bool = True) -> dict[str, Any] | None:
    return run(build_lark_cli_command(args), capture_json=capture_json)


def run_lark_with_json_file(
    args: list[str],
    *,
    json_flag: str,
    json_path: Path,
    capture_json: bool = True,
) -> dict[str, Any] | None:
    return run(build_lark_cli_command([*args, json_flag, f"@{json_path.as_posix()}"]), capture_json=capture_json)


def validate_date(value: str) -> str:
    return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")


def resolve_base_token(feishu_url: str | None, base_token: str | None) -> str:
    if base_token:
        return base_token
    if not feishu_url:
        raise ValueError("Either --feishu-url or --base-token is required.")
    inspected = run_lark(["base", "+url-resolve", "--url", feishu_url, "--as", "user", "--format", "json"], capture_json=True)
    token = str((inspected or {}).get("data", {}).get("base_token", "")).strip()
    if not token:
        raise RuntimeError("Feishu URL did not resolve to a bitable base_token.")
    return token


def latest_scraper_json(output_dir: Path, submitted_date: str) -> Path:
    dated_dir = output_dir / submitted_date
    candidates = sorted(dated_dir.glob("arxiv_cs_ai_recent_*.json"), key=lambda path: path.stat().st_mtime)
    if not candidates:
        raise FileNotFoundError(f"No scraper JSON found under {dated_dir}")
    return candidates[-1]


def latest_pipeline_csv(output_dir: Path) -> Path:
    candidates = sorted(output_dir.glob("outreach_candidates_*.csv"), key=lambda path: path.stat().st_mtime)
    if not candidates:
        raise FileNotFoundError(f"No pipeline CSV found under {output_dir}")
    return candidates[-1]


def fill_contact_placeholders(input_csv: Path, output_csv: Path) -> dict[str, int]:
    with input_csv.open("r", newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
        fieldnames = list(rows[0].keys()) if rows else DEFAULT_FIELDS

    real_email_count = 0
    placeholder_count = 0
    for row in rows:
        contact = (row.get("联系方式") or "").strip()
        contact_type = (row.get("联系方式类型") or "").strip()
        if contact:
            if "邮箱" in contact_type:
                real_email_count += 1
            continue
        row["联系方式"] = CONTACT_PLACEHOLDER
        row["联系方式类型"] = "未找到"
        placeholder_count += 1

    with output_csv.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return {"records": len(rows), "real_email_count": real_email_count, "not_found_count": placeholder_count}


def create_feishu_table(base_token: str, table_name: str, execute: bool) -> str:
    fields_path = Path("pipeline_outputs") / f"feishu_{table_name}_fields.json"
    fields_path.parent.mkdir(parents=True, exist_ok=True)
    fields_path.write_text(json.dumps(FIELD_DEFINITIONS, ensure_ascii=False), encoding="utf-8")
    command = [
        "base",
        "+table-create",
        "--base-token",
        base_token,
        "--name",
        table_name,
        "--format",
        "json",
    ]
    run_lark_with_json_file([*command, "--dry-run"], json_flag="--fields", json_path=fields_path, capture_json=True)
    if not execute:
        print("Dry-run only: table was not created. Add --execute to write to Feishu.")
        return ""
    created = run_lark_with_json_file(command, json_flag="--fields", json_path=fields_path, capture_json=True)
    table = (created or {}).get("data", {}).get("table", {})
    table_id = str(table.get("id", "")).strip()
    if not table_id:
        raise RuntimeError("Table create succeeded but no table ID was returned.")
    return table_id


def verify_table(base_token: str, table_id: str, output_path: Path) -> dict[str, int]:
    response = run_lark(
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
        ],
        capture_json=True,
    )
    output_path.write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")
    data = (response or {}).get("data", {})
    fields = data.get("fields", [])
    rows = data.get("data", [])
    stats = {"records": len(rows)}
    for field in DEFAULT_FIELDS:
        if field not in fields:
            stats[field] = -1
            continue
        index = fields.index(field)
        stats[field] = sum(1 for row in rows if row[index] not in (None, "", []))
    if "联系方式类型" in fields:
        index = fields.index("联系方式类型")
        stats["真实邮箱数量"] = sum(1 for row in rows if isinstance(row[index], list) and "邮箱" in row[index])
        stats["未找到邮箱数量"] = sum(1 for row in rows if isinstance(row[index], list) and "未找到" in row[index])
    return stats


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the daily arXiv -> pipeline -> Feishu workflow.")
    parser.add_argument("--submitted-date", required=True, type=validate_date, help="arXiv submitted date, YYYY-MM-DD.")
    parser.add_argument("--table-name", required=True, help="New Feishu table name, e.g. 7.19mapping.")
    parser.add_argument("--feishu-url", help="Feishu wiki/base URL. Wiki URLs are unwrapped automatically.")
    parser.add_argument("--base-token", help="Feishu bitable/base token. Overrides --feishu-url.")
    parser.add_argument("--limit", type=int, default=40, help="Candidate row limit. Default: 40.")
    parser.add_argument("--category", default="cs.AI", help="arXiv category. Default: cs.AI.")
    parser.add_argument(
        "--source",
        choices=["oai", "api", "html"],
        default="oai",
        help="Scraper data source. Default: oai (OAI-PMH, full abstracts, no rate-limit). Use api or html as fallback.",
    )
    parser.add_argument("--max-results", type=int, default=2000, help="Scraper max results (api mode only). Default: 2000.")
    parser.add_argument("--oai-window-days", type=int, default=3, help="OAI datestamp window days (oai mode). Default: 3.")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--pipeline-output-dir", type=Path, default=Path("pipeline_outputs"))
    parser.add_argument("--contact-workers", type=int, default=4)
    parser.add_argument("--analysis-workers", type=int, default=4)
    parser.add_argument("--email-workers", type=int, default=4)
    parser.add_argument("--education-workers", type=int, default=4)
    parser.add_argument("--pdf-pages", type=int, default=5)
    parser.add_argument("--skip-scrape", action="store_true", help="Use latest local JSON for --submitted-date.")
    parser.add_argument(
        "--skip-education",
        action="store_true",
        help="Skip public education lookup. By default the workflow fills 学历层次 and 学历依据.",
    )
    parser.add_argument("--execute", action="store_true", help="Actually create table and records. Default is dry-run.")
    return parser


def main() -> int:
    args = build_arg_parser().parse_args()
    base_token = resolve_base_token(args.feishu_url, args.base_token)

    if not args.skip_scrape:
        scraper_cmd = [
            sys.executable,
            "scrape_arxiv_recent.py",
            "--submitted-date",
            args.submitted_date,
            "--category",
            args.category,
            "--source",
            args.source,
            "--output-dir",
            str(args.output_dir),
        ]
        if args.source == "oai":
            scraper_cmd.extend(["--oai-window-days", str(args.oai_window_days)])
        if args.source == "api":
            scraper_cmd.extend(["--max-results", str(args.max_results)])
        run(scraper_cmd)

    scraper_json = latest_scraper_json(args.output_dir, args.submitted_date)
    pipeline_cmd = [
        sys.executable,
        "pipeline.py",
        "--input-json",
        str(scraper_json),
        "--output-dir",
        str(args.pipeline_output_dir),
        "--limit",
        str(args.limit),
        "--find-contacts",
        "--contact-workers",
        str(args.contact_workers),
        "--pdf-pages",
        str(args.pdf_pages),
        "--resolve-contacts-with-gpt",
        "--analyze-papers",
        "--analysis-limit",
        str(args.max_results),
        "--analysis-workers",
        str(args.analysis_workers),
        "--generate-emails",
        "--email-workers",
        str(args.email_workers),
    ]
    if not args.skip_education:
        pipeline_cmd.extend(["--enrich-education", "--education-workers", str(args.education_workers)])
    run(pipeline_cmd)

    pipeline_csv = latest_pipeline_csv(args.pipeline_output_dir)
    completed_csv = args.pipeline_output_dir / f"{pipeline_csv.stem}_completed.csv"
    local_stats = fill_contact_placeholders(pipeline_csv, completed_csv)

    table_id = create_feishu_table(base_token, args.table_name, execute=args.execute)
    if not args.execute:
        print(json.dumps({"ok": True, "mode": "dry-run", "csv": str(completed_csv), **local_stats}, ensure_ascii=False))
        return 0

    sync_csv_to_feishu(completed_csv, base_token, table_id, DEFAULT_FIELDS, execute=False)
    sync_csv_to_feishu(completed_csv, base_token, table_id, DEFAULT_FIELDS, execute=True)

    verify_path = args.pipeline_output_dir / f"feishu_{args.table_name}_verify.json"
    verify_stats = verify_table(base_token, table_id, verify_path)
    result = {
        "ok": True,
        "base_token": base_token,
        "table_id": table_id,
        "table_name": args.table_name,
        "source_json": str(scraper_json),
        "completed_csv": str(completed_csv),
        "verify_json": str(verify_path),
        "local_stats": local_stats,
        "verify_stats": verify_stats,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
