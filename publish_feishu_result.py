#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
from pathlib import Path

from feishu_sync import DEFAULT_FIELDS, sync_csv_to_feishu
from run_arxiv_feishu_workflow import BASE_TOKEN, create_feishu_table, verify_table


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish a completed outreach CSV to Feishu and verify it.")
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--table-name", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("pipeline_outputs"))
    args = parser.parse_args()

    table_id = create_feishu_table(BASE_TOKEN, args.table_name, execute=True)
    sync_csv_to_feishu(args.csv, BASE_TOKEN, table_id, DEFAULT_FIELDS, execute=False)
    sync_csv_to_feishu(args.csv, BASE_TOKEN, table_id, DEFAULT_FIELDS, execute=True)

    verify_path = args.output_dir / f"feishu_{args.table_name}_verify.json"
    verify_stats = verify_table(BASE_TOKEN, table_id, verify_path)
    result = {
        "base_token": BASE_TOKEN,
        "table_id": table_id,
        "verify_json": str(verify_path),
        "verify_stats": verify_stats,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
