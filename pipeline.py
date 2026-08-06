#!/usr/bin/env python3
"""Run the semi-automated arXiv outreach workflow.

This entry point starts from scraper JSON output. It creates a candidate author
file and can optionally call APIs to find contacts, enrich papers, and draft emails.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from author_education import enrich_candidate_education
from author_enrichment import enrich_candidates
from author_screening import build_author_candidates
from contact_finder import enrich_contacts_fast
from email_generator import build_deepseek_client, generate_email
from models import AuthorCandidate, PaperRecord
from paper_analysis import analyze_paper, build_gpt_client


CANDIDATE_FIELDNAMES = [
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


def find_latest_scraper_json(input_dir: Path) -> Path:
    candidates = list(input_dir.rglob("arxiv_cs_ai_recent_*.json"))
    if not candidates:
        raise FileNotFoundError(f"No arxiv_cs_ai_recent_*.json files found under {input_dir}.")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def load_papers(path: Path) -> list[PaperRecord]:
    data: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return [PaperRecord.from_scraper_json(row) for row in data]


def write_candidates_csv(path: Path, candidates: list[AuthorCandidate]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_FIELDNAMES)
        writer.writeheader()
        for candidate in candidates:
            writer.writerow(candidate.to_row())


def write_candidates_json(path: Path, candidates: list[AuthorCandidate]) -> None:
    rows = [candidate.to_row() for candidate in candidates]
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def apply_paper_analysis(papers: list[PaperRecord], limit: int | None, max_workers: int = 4) -> None:
    client = build_gpt_client()
    selected = papers[:limit] if limit is not None else list(papers)
    if max_workers <= 1:
        for paper in selected:
            analyze_paper(paper, client)
        return

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(analyze_paper, paper, client) for paper in selected]
        for future in as_completed(futures):
            future.result()


def apply_email_generation(candidates: list[AuthorCandidate], limit: int | None, max_workers: int = 4) -> None:
    client = build_deepseek_client()
    selected = candidates[:limit] if limit is not None else list(candidates)

    def generate_for_candidate(candidate: AuthorCandidate) -> None:
        try:
            draft = generate_email(candidate, client)
        except RuntimeError as exc:
            candidate.candidate_reason = f"{candidate.candidate_reason} Email generation failed: {exc}".strip()
            return
        candidate.email_subject = draft.subject
        candidate.email_body = draft.body

    if max_workers <= 1:
        for candidate in selected:
            generate_for_candidate(candidate)
        return

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(generate_for_candidate, candidate) for candidate in selected]
        for future in as_completed(futures):
            future.result()


def unique_candidate_papers(candidates: list[AuthorCandidate]) -> list[PaperRecord]:
    papers_by_id: dict[str, PaperRecord] = {}
    for candidate in candidates:
        papers_by_id.setdefault(candidate.paper.arxiv_id, candidate.paper)
    return list(papers_by_id.values())

def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Build likely Chinese-name author candidates from scraper JSON, then "
            "optionally enrich contacts, analyze papers, and generate cold emails."
        )
    )
    parser.add_argument("--input-json", type=Path, help="Specific arXiv scraper JSON file.")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory to search when --input-json is omitted. Default: outputs.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("pipeline_outputs"),
        help="Directory for candidate CSV/JSON files. Default: pipeline_outputs.",
    )
    parser.add_argument("--threshold", type=float, default=0.60, help="Candidate score threshold.")
    parser.add_argument("--limit", type=int, help="Limit candidates after screening.")
    parser.add_argument(
        "--find-contacts",
        action="store_true",
        help="Use APIs and cached PDF first-page extraction to enrich affiliations and emails.",
    )
    parser.add_argument(
        "--contact-workers",
        type=int,
        default=6,
        help="Concurrent paper-level contact lookups. Default: 6.",
    )
    parser.add_argument(
        "--pdf-pages",
        type=int,
        default=2,
        help="PDF pages to extract for emails/institutions. Default: 2.",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Skip PDF download/extraction during contact finding.",
    )
    parser.add_argument(
        "--no-semantic-scholar",
        action="store_true",
        help="Skip Semantic Scholar metadata lookup during contact finding.",
    )
    parser.add_argument(
        "--resolve-contacts-with-gpt",
        action="store_true",
        help="Use the GPT-compatible model once per paper to map PDF emails/institutions to target authors.",
    )
    parser.add_argument(
        "--analyze-papers",
        action="store_true",
        help="Call the GPT-compatible model API to fill 研究方向标签 and 关键词.",
    )
    parser.add_argument("--analysis-limit", type=int, help="Maximum papers to analyze in this run.")
    parser.add_argument("--analysis-workers", type=int, default=4, help="Concurrent paper analysis calls. Default: 4.")
    parser.add_argument(
        "--generate-emails",
        action="store_true",
        help="Call the DeepSeek-compatible model API to fill 邮件主题 and 邮件正文.",
    )
    parser.add_argument("--email-limit", type=int, help="Maximum email drafts to generate in this run.")
    parser.add_argument("--email-workers", type=int, default=4, help="Concurrent email generation calls. Default: 4.")
    parser.add_argument(
        "--enrich-education",
        action="store_true",
        help="Search public profiles and use GPT to fill 学历层次 and 学历依据 conservatively.",
    )
    parser.add_argument(
        "--education-search-results",
        type=int,
        default=6,
        help="Maximum public search results to inspect per candidate. Default: 6.",
    )
    parser.add_argument(
        "--education-workers",
        type=int,
        default=4,
        help="Concurrent public education lookups. Default: 4.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    input_json = args.input_json or find_latest_scraper_json(args.input_dir)

    papers = load_papers(input_json)
    candidates = build_author_candidates(papers, threshold=args.threshold)
    enrich_candidates(candidates)
    if args.limit is not None:
        candidates = candidates[: args.limit]

    if args.analyze_papers:
        try:
            apply_paper_analysis(unique_candidate_papers(candidates), args.analysis_limit, max_workers=args.analysis_workers)
        except RuntimeError as exc:
            print(f"Paper analysis failed: {exc}", file=sys.stderr)
            return 2

    if args.find_contacts:
        enrich_contacts_fast(
            candidates,
            pages=args.pdf_pages,
            max_workers=args.contact_workers,
            enable_semantic_scholar=not args.no_semantic_scholar,
            enable_pdf=not args.no_pdf,
            resolve_with_gpt=args.resolve_contacts_with_gpt,
            gpt_client=build_gpt_client() if args.resolve_contacts_with_gpt else None,
        )

    if args.enrich_education:
        try:
            enrich_candidate_education(
                candidates,
                build_gpt_client(),
                max_results=args.education_search_results,
                max_workers=args.education_workers,
            )
        except RuntimeError as exc:
            print(f"Education enrichment failed: {exc}", file=sys.stderr)
            return 2

    if args.generate_emails:
        try:
            apply_email_generation(candidates, args.email_limit, max_workers=args.email_workers)
        except RuntimeError as exc:
            print(f"Email generation failed: {exc}", file=sys.stderr)
            return 2

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = args.output_dir / f"outreach_candidates_{stamp}.csv"
    json_path = args.output_dir / f"outreach_candidates_{stamp}.json"
    write_candidates_csv(csv_path, candidates)
    write_candidates_json(json_path, candidates)

    print(f"Input JSON: {input_json}")
    print(f"Papers loaded: {len(papers)}")
    print(f"Candidate authors: {len(candidates)}")
    print(f"CSV: {csv_path}")
    print(f"JSON: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())




