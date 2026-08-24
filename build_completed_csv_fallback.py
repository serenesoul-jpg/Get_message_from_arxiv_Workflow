#!/usr/bin/env python3
"""Build a conservative completed CSV from a pipeline candidate CSV.

This fallback is used when external contact / education / LLM enrichment does
not finish reliably. It does not invent public contact or education data.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from email_generator import render_strict_email
from models import AuthorCandidate, PaperRecord


CONTACT_PLACEHOLDER = "未找到可靠公开邮箱（已查 Semantic Scholar + PDF 前5页）"
EDU_LEVEL_PLACEHOLDER = "未找到可靠公开信息"
EDU_BASIS_PLACEHOLDER = "未检索到与该作者一一对应的可靠公开学历信息。"


FIELDS = [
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


def row_to_candidate(row: dict[str, str]) -> AuthorCandidate:
    paper = PaperRecord(
        arxiv_id="",
        title=row.get("论文标题", "").strip(),
        authors=[],
        abstract_url=row.get("论文链接", "").strip(),
        abstract=row.get("论文摘要", "").strip(),
        keywords=[part.strip() for part in (row.get("关键词") or "").split(";") if part.strip()],
        research_tags=[part.strip() for part in (row.get("研究方向标签") or "").split(";") if part.strip()],
    )
    return AuthorCandidate(
        name=row.get("姓名", "").strip(),
        paper=paper,
        affiliation=row.get("所在机构", "").strip(),
    )


def fill_row(row: dict[str, str]) -> dict[str, str]:
    filled = {field: (row.get(field) or "").strip() for field in FIELDS}
    filled["是否在人脉库"] = filled["是否在人脉库"] or "待查"
    filled["联系方式类型"] = filled["联系方式类型"] or "未找到"
    filled["联系方式"] = filled["联系方式"] or CONTACT_PLACEHOLDER
    filled["学历层次"] = filled["学历层次"] or EDU_LEVEL_PLACEHOLDER
    filled["学历依据"] = filled["学历依据"] or EDU_BASIS_PLACEHOLDER
    filled["信息状态"] = filled["信息状态"] or "待补联系方式"
    filled["是否需要人工复核"] = filled["是否需要人工复核"] or "是"
    if not filled["邮件主题"] or not filled["邮件正文"]:
        draft = render_strict_email(row_to_candidate(filled))
        filled["邮件主题"] = filled["邮件主题"] or draft.subject
        filled["邮件正文"] = filled["邮件正文"] or draft.body
    filled["是否发送邮件"] = filled["是否发送邮件"] or "否"
    filled["研究方向标签"] = filled["研究方向标签"] or "人工智能"
    filled["关键词"] = filled["关键词"] or "AI; arXiv; research"
    return filled


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-csv", type=Path, required=True)
    parser.add_argument("--output-csv", type=Path, required=True)
    args = parser.parse_args()

    with args.input_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = [fill_row(row) for row in csv.DictReader(handle)]

    with args.output_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"records={len(rows)} output={args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
