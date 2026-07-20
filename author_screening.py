#!/usr/bin/env python3
"""Candidate scoring for likely Chinese romanized author names."""

from __future__ import annotations

import re

from models import AuthorCandidate, PaperRecord
from scrape_arxiv_recent import COMMON_CHINESE_SURNAMES, PINYINISH_TOKENS, flag_likely_chinese_name


CHINESE_INSTITUTION_HINTS = {
    "beijing",
    "peking",
    "tsinghua",
    "shanghai",
    "zhejiang",
    "fudan",
    "nanjing",
    "wuhan",
    "xian",
    "xi'an",
    "hong kong",
    "macau",
    "taiwan",
    "chinese academy",
    "china",
}

CHINESE_EMAIL_HINTS = {
    ".cn",
    "pku.edu",
    "tsinghua.edu",
    "sjtu.edu",
    "zju.edu",
    "fudan.edu",
    "ustc.edu",
    "hust.edu",
    "nju.edu",
    "buaa.edu",
    "bnu.edu",
    "hit.edu",
    "cuhk.edu",
    "cityu.edu",
    "hku.hk",
}


def normalize_name_tokens(name: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z]+", name.replace("-", " ").replace(".", " "))
    return [token.lower() for token in tokens if len(token) > 1]


def score_candidate_name(name: str, affiliation: str = "", contact: str = "") -> tuple[bool, float, str]:
    flag = flag_likely_chinese_name(name)
    score = flag.confidence
    reasons = [flag.reason]

    tokens = normalize_name_tokens(name)
    if tokens:
        family_hits = [token for token in {tokens[0], tokens[-1]} if token in COMMON_CHINESE_SURNAMES]
        pinyin_hits = [token for token in tokens if token in PINYINISH_TOKENS]
        if family_hits:
            score = max(score, 0.55)
            reasons.append(f"Name contains common Chinese family-name token(s): {', '.join(family_hits)}.")
        if len(pinyin_hits) >= 2:
            score = max(score, 0.58)
            reasons.append(f"Name has multiple pinyin-like token(s): {', '.join(sorted(set(pinyin_hits)))}.")

    lower_affiliation = affiliation.lower()
    if lower_affiliation and any(hint in lower_affiliation for hint in CHINESE_INSTITUTION_HINTS):
        score += 0.12
        reasons.append("Affiliation contains China-region institution hint.")

    lower_contact = contact.lower()
    if lower_contact and any(hint in lower_contact for hint in CHINESE_EMAIL_HINTS):
        score += 0.10
        reasons.append("Contact domain contains China-region email hint.")

    score = min(score, 0.95)
    return score >= 0.60, score, " ".join(reasons)


def build_author_candidates(papers: list[PaperRecord], threshold: float = 0.60) -> list[AuthorCandidate]:
    candidates: list[AuthorCandidate] = []
    for paper in papers:
        for author in paper.authors:
            is_candidate, score, reason = score_candidate_name(author)
            if score < threshold:
                continue
            candidates.append(
                AuthorCandidate(
                    name=author,
                    paper=paper,
                    likely_chinese_name_candidate=is_candidate,
                    candidate_score=score,
                    candidate_reason=reason,
                    info_status="待补联系方式",
                    needs_review=True,
                )
            )
    return candidates
