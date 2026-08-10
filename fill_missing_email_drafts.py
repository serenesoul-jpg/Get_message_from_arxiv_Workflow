#!/usr/bin/env python3
"""Fill missing email subject/body fields in an outreach CSV."""

from __future__ import annotations

import argparse
import csv
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from email_generator import first_name, load_prompt, parse_email_draft
from llm_client import ChatCompletionClient, ChatModelConfig


FIELDNAMES = [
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


def build_client(provider: str) -> ChatCompletionClient:
    if provider == "gpt":
        config = ChatModelConfig.from_env(
            key_env="GPT_API_KEY",
            model_env="GPT_MODEL",
        )
    else:
        config = ChatModelConfig.from_env(
            key_env="DEEPSEEK_API_KEY",
            model_env="DEEPSEEK_MODEL",
            default_model="deepseek-chat",
        )
    config.retries = 4
    config.sleep_seconds = 3
    config.timeout = 90
    return ChatCompletionClient(config)


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def is_missing(row: dict[str, str]) -> bool:
    return not (row.get("邮件主题") or "").strip() or not (row.get("邮件正文") or "").strip()


def build_user_input(row: dict[str, str]) -> str:
    return (
        f"学者姓名：{row.get('姓名', '')}\n"
        f"称呼：{first_name(row.get('姓名', ''))}\n"
        f"所在机构：{row.get('所在机构') or '未知机构'}\n"
        f"论文标题：{row.get('论文标题', '')}\n"
        f"论文摘要：{row.get('论文摘要', '')}\n"
        f"论文链接：{row.get('论文链接', '')}\n"
    )


def generate_for_row(index: int, row: dict[str, str], system_prompt: str, provider: str) -> tuple[int, str, str, str | None]:
    client = build_client(provider)
    user_input = build_user_input(row)
    try:
        raw = client.complete(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"以下是信息：\n【\n{user_input}\n】\n现在请按照格式输出邮件主题和内容"},
            ],
            temperature=0.35,
            max_tokens=1800,
        )
        draft = parse_email_draft(raw)
        if not draft.subject or not draft.body:
            return index, "", "", "empty parsed subject/body"
        return index, draft.subject, draft.body, None
    except Exception as exc:  # noqa: BLE001 - report and retry in later pass.
        return index, "", "", str(exc)


def fill_pass(
    rows: list[dict[str, str]],
    *,
    max_workers: int,
    batch_size: int,
    output_csv: Path,
    provider: str,
) -> tuple[int, int]:
    missing_indexes = [index for index, row in enumerate(rows) if is_missing(row)]
    selected = missing_indexes[:batch_size] if batch_size else missing_indexes
    if not selected:
        return 0, 0

    system_prompt = load_prompt()
    filled = 0
    failed = 0
    started = time.time()
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(generate_for_row, index, rows[index], system_prompt, provider) for index in selected]
        for done, future in enumerate(as_completed(futures), start=1):
            index, subject, body, error = future.result()
            if error:
                failed += 1
                print(f"[{done}/{len(selected)}] failed row={index + 1} name={rows[index].get('姓名', '')}: {error}", flush=True)
                continue
            rows[index]["邮件主题"] = subject
            rows[index]["邮件正文"] = body
            filled += 1
            print(f"[{done}/{len(selected)}] filled row={index + 1} name={rows[index].get('姓名', '')}", flush=True)
            write_rows(output_csv, rows)

    write_rows(output_csv, rows)
    elapsed = round(time.time() - started, 1)
    print(f"pass complete: selected={len(selected)} filled={filled} failed={failed} remaining={sum(1 for r in rows if is_missing(r))} elapsed={elapsed}s", flush=True)
    return filled, failed


def main() -> int:
    parser = argparse.ArgumentParser(description="Fill missing 邮件主题 and 邮件正文 in a completed outreach CSV.")
    parser.add_argument("--input-csv", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    parser.add_argument("--max-workers", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=0, help="0 means all missing rows.")
    parser.add_argument("--passes", type=int, default=1)
    parser.add_argument("--provider", choices=["deepseek", "gpt"], default="deepseek")
    args = parser.parse_args()

    rows = load_rows(args.output_csv if args.output_csv.exists() else args.input_csv)
    write_rows(args.output_csv, rows)
    for pass_index in range(1, args.passes + 1):
        remaining = sum(1 for row in rows if is_missing(row))
        print(f"pass {pass_index}/{args.passes}: remaining={remaining}", flush=True)
        if remaining == 0:
            break
        filled, failed = fill_pass(
            rows,
            max_workers=args.max_workers,
            batch_size=args.batch_size,
            output_csv=args.output_csv,
            provider=args.provider,
        )
        if filled == 0 and failed == 0:
            break
    print(f"final remaining={sum(1 for row in rows if is_missing(row))}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
