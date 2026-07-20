#!/usr/bin/env python3
"""Basic author contact enrichment helpers.

This first version only uses text already present in scraper output. A later
version can add PDF first-page extraction behind the same interface.
"""

from __future__ import annotations

import re

from models import AuthorCandidate, PaperRecord


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def extract_emails(text: str) -> list[str]:
    emails = EMAIL_RE.findall(text or "")
    deduped: list[str] = []
    for email in emails:
        normalized = email.strip().strip(".,;:)")
        if normalized and normalized not in deduped:
            deduped.append(normalized)
    return deduped


def paper_text_for_contact_search(paper: PaperRecord) -> str:
    return "\n".join([paper.abstract, paper.comments, paper.title])


def email_matches_author(email: str, author_name: str) -> bool:
    local_part = email.split("@", 1)[0].lower()
    name_tokens = [token.lower() for token in re.findall(r"[A-Za-z]+", author_name) if len(token) > 1]
    if not name_tokens:
        return False
    return any(token in local_part for token in name_tokens)


def enrich_candidate_contact(candidate: AuthorCandidate) -> None:
    emails = extract_emails(paper_text_for_contact_search(candidate.paper))
    if not emails:
        return

    matched = [email for email in emails if email_matches_author(email, candidate.name)]
    if matched:
        candidate.contact_type = "邮箱"
        candidate.contact = matched[0]
        candidate.info_status = "待查人脉库"
        return

    if len(emails) == 1 and len(candidate.paper.authors) == 1:
        candidate.contact_type = "邮箱"
        candidate.contact = emails[0]
        candidate.info_status = "待确认邮箱归属"
        candidate.needs_review = True


def enrich_candidates(candidates: list[AuthorCandidate]) -> None:
    for candidate in candidates:
        enrich_candidate_contact(candidate)


