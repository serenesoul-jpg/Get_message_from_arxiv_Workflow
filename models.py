#!/usr/bin/env python3
"""Shared data structures for the arXiv outreach workflow."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class PaperRecord:
    arxiv_id: str
    title: str
    authors: list[str]
    abstract_url: str
    pdf_url: str = ""
    abstract: str = ""
    subjects: str = ""
    comments: str = ""
    published: str = ""
    updated: str = ""
    keywords: list[str] = field(default_factory=list)
    research_tags: list[str] = field(default_factory=list)
    application_domains: list[str] = field(default_factory=list)

    @classmethod
    def from_scraper_json(cls, row: dict[str, Any]) -> "PaperRecord":
        return cls(
            arxiv_id=str(row.get("arxiv_id", "")).strip(),
            title=str(row.get("title", "")).strip(),
            authors=list(row.get("authors") or []),
            abstract_url=str(row.get("abstract_url", "")).strip(),
            pdf_url=str(row.get("pdf_url", "")).strip(),
            abstract=str(row.get("abstract", "")).strip(),
            subjects=str(row.get("subjects", "")).strip(),
            comments=str(row.get("comments", "")).strip(),
            published=str(row.get("published", "")).strip(),
            updated=str(row.get("updated", "")).strip(),
            keywords=list(row.get("keywords") or []),
            research_tags=list(row.get("research_tags") or []),
            application_domains=list(row.get("application_domains") or []),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuthorCandidate:
    name: str
    paper: PaperRecord
    affiliation: str = ""
    contact_type: str = ""
    contact: str = ""
    education_level: str = ""
    education_evidence: str = ""
    likely_chinese_name_candidate: bool = False
    candidate_score: float = 0.0
    candidate_reason: str = ""
    network_status: str = "待查"
    info_status: str = "待补联系方式"
    needs_review: bool = True
    email_subject: str = ""
    email_body: str = ""

    def to_row(self) -> dict[str, str]:
        return {
            "姓名": self.name,
            "是否在人脉库": self.network_status,
            "所在机构": self.affiliation,
            "论文链接": self.paper.abstract_url,
            "论文标题": self.paper.title,
            "论文摘要": self.paper.abstract,
            "研究方向标签": "; ".join(self.paper.research_tags),
            "关键词": "; ".join(self.paper.keywords),
            "联系方式类型": self.contact_type,
            "联系方式": self.contact,
            "学历层次": self.education_level,
            "学历依据": self.education_evidence,
            "候选分数": f"{self.candidate_score:.2f}",
            "候选理由": self.candidate_reason,
            "信息状态": self.info_status,
            "是否需要人工复核": "是" if self.needs_review else "否",
            "邮件主题": self.email_subject,
            "邮件正文": self.email_body,
            "是否发送邮件": "否",
        }


@dataclass
class EmailDraft:
    subject: str
    body: str
    raw_text: str

    def to_dict(self) -> dict[str, str]:
        return {"邮件主题": self.subject, "邮件正文": self.body}
