#!/usr/bin/env python3
"""LLM-assisted paper tagging for outreach prioritization."""

from __future__ import annotations

import json

from llm_client import ChatCompletionClient, ChatModelConfig
from models import PaperRecord


PAPER_ANALYSIS_PROMPT = """你是一位 AI 研究分析员。请根据论文标题、摘要和 arXiv subjects，输出严格 JSON。
字段：
- keywords: 3-6 个英文或中文关键词
- research_tags: 1-3 个中文研究方向标签，每个 12 字以内
- application_domains: 1-4 个中文产业落地方向，例如具身智能、医疗、金融、制造业、教育、科研工具
不要输出 JSON 以外的解释。"""


def build_paper_analysis_input(paper: PaperRecord) -> str:
    return (
        f"arXiv ID: {paper.arxiv_id}\n"
        f"Title: {paper.title}\n"
        f"Subjects: {paper.subjects}\n"
        f"Abstract: {paper.abstract}\n"
    )


def parse_json_object(text: str) -> dict[str, object]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()
    return json.loads(cleaned)


def analyze_paper(paper: PaperRecord, client: ChatCompletionClient) -> PaperRecord:
    raw = client.complete(
        [
            {"role": "system", "content": PAPER_ANALYSIS_PROMPT},
            {"role": "user", "content": build_paper_analysis_input(paper)},
        ],
        temperature=0.2,
        max_tokens=700,
        response_format={"type": "json_object"},
    )
    parsed = parse_json_object(raw)
    paper.keywords = [str(item).strip() for item in parsed.get("keywords", []) if str(item).strip()]
    paper.research_tags = [str(item).strip() for item in parsed.get("research_tags", []) if str(item).strip()]
    paper.application_domains = [
        str(item).strip() for item in parsed.get("application_domains", []) if str(item).strip()
    ]
    return paper


def build_gpt_client() -> ChatCompletionClient:
    config = ChatModelConfig.from_env(
        key_env="GPT_API_KEY",
        model_env="GPT_MODEL",
    )
    return ChatCompletionClient(config)
