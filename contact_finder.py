#!/usr/bin/env python3
"""Efficient API-backed contact and affiliation enrichment.

The flow is intentionally paper-centric: each paper is queried once through
metadata APIs and, if needed, its PDF is downloaded once and cached. Candidate
authors then reuse the shared paper-level evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llm_client import ChatCompletionClient
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from author_screening import score_candidate_name
from models import AuthorCandidate, PaperRecord


SEMANTIC_SCHOLAR_API = "https://api.semanticscholar.org/graph/v1"
OPENALEX_API = "https://api.openalex.org"
USER_AGENT = "arxiv-outreach-contact-finder/0.1 (mailto:research@miracleplus.com)"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BRACED_EMAIL_RE = re.compile(r"\{(?P<locals>[A-Za-z0-9._%+\-,\s]+)\}@(?P<domain>[A-Za-z0-9.-]+\.[A-Za-z]{2,})")
INSTITUTION_LINE_RE = re.compile(
    r"\b(university|institute|laborator(?:y|ies)|lab\b|college|school|academy|department|centre|center|research|hospital|corporation|inc\b|ltd\b|ai lab)\b",
    re.IGNORECASE,
)

def build_ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


@dataclass
class PaperContactEvidence:
    paper_key: str
    emails: list[str] = field(default_factory=list)
    author_affiliations: dict[str, str] = field(default_factory=dict)
    author_emails: dict[str, str] = field(default_factory=dict)
    author_urls: dict[str, str] = field(default_factory=dict)
    institution_lines: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    pdf_text: str = ""


class HttpJsonClient:
    def __init__(self, timeout: int = 25, retries: int = 2, sleep_seconds: float = 1.2) -> None:
        self.timeout = timeout
        self.retries = retries
        self.sleep_seconds = sleep_seconds

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        request_headers = {"User-Agent": USER_AGENT, **(headers or {})}
        request = Request(url, headers=request_headers)
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                with urlopen(request, timeout=self.timeout, context=build_ssl_context()) as response:
                    return json.loads(response.read().decode("utf-8", errors="replace"))
            except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = exc
                if isinstance(exc, HTTPError) and exc.code == 404:
                    break
                if attempt < self.retries:
                    time.sleep(self.sleep_seconds)
        raise RuntimeError(f"GET failed for {url}: {last_error}") from last_error


def stable_cache_name(value: str, suffix: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{digest}{suffix}"


def normalize_person_name(name: str) -> str:
    tokens = re.findall(r"[A-Za-z]+", name.lower())
    return " ".join(tokens)


def arxiv_id_without_version(arxiv_id: str) -> str:
    return re.sub(r"v\d+$", "", arxiv_id.strip())


def extract_emails(text: str) -> list[str]:
    emails: list[str] = []
    for match in BRACED_EMAIL_RE.finditer(text or ""):
        domain = match.group("domain")
        locals_part = match.group("locals")
        for local_part in re.split(r"[,\s]+", locals_part):
            local_part = local_part.strip().strip("{}")
            if local_part:
                emails.append(f"{local_part}@{domain}")

    emails.extend(EMAIL_RE.findall(text or ""))
    deduped: list[str] = []
    for email in emails:
        normalized = email.strip().strip(".,;:)]}").lower()
        if normalized and normalized not in deduped:
            deduped.append(normalized)
    return deduped


def email_matches_author(email: str, author_name: str) -> bool:
    local_part = email.split("@", 1)[0].lower()
    tokens = [token for token in re.findall(r"[A-Za-z]+", author_name.lower()) if len(token) > 1]
    if not tokens:
        return False
    first = tokens[0]
    last = tokens[-1]
    compact = "".join(tokens)
    candidates = {first, last, compact, f"{first}{last}", f"{last}{first}", f"{first[0]}{last}"}
    return any(candidate and candidate in local_part for candidate in candidates)


def extract_institution_lines(text: str, max_lines: int = 12) -> list[str]:
    lines = []
    for raw_line in (text or "").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if len(line) < 8 or len(line) > 240:
            continue
        if INSTITUTION_LINE_RE.search(line):
            lines.append(line)
    deduped: list[str] = []
    for line in lines:
        if line not in deduped:
            deduped.append(line)
        if len(deduped) >= max_lines:
            break
    return deduped


class SemanticScholarClient:
    def __init__(self, http: HttpJsonClient) -> None:
        self.http = http
        self.api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()

    def fetch_paper_authors(self, paper: PaperRecord) -> dict[str, Any]:
        headers = {"x-api-key": self.api_key} if self.api_key else {}
        fields = "name,affiliations,url"
        errors: list[str] = []
        for paper_id in dict.fromkeys([f"ARXIV:{paper.arxiv_id}", f"ARXIV:{arxiv_id_without_version(paper.arxiv_id)}"]):
            url = f"{SEMANTIC_SCHOLAR_API}/paper/{quote(paper_id, safe=':')}/authors?{urlencode({'fields': fields, 'limit': 1000})}"
            try:
                return self.http.get_json(url, headers=headers)
            except RuntimeError as exc:
                errors.append(str(exc))
        return {"data": [], "errors": errors}


class OpenAlexClient:
    def __init__(self, http: HttpJsonClient) -> None:
        self.http = http
        self.api_key = os.environ.get("OPENALEX_API_KEY", "").strip()

    def fetch_work(self, paper: PaperRecord) -> dict[str, Any]:
        if not self.api_key:
            return {}
        params = {
            "filter": f"ids.openalex:{paper.arxiv_id}",
            "select": "id,title,authorships",
            "api_key": self.api_key,
        }
        try:
            return self.http.get_json(f"{OPENALEX_API}/works?{urlencode(params)}")
        except RuntimeError:
            return {}


def download_pdf(pdf_url: str, cache_dir: Path, timeout: int = 35) -> Path | None:
    if not pdf_url:
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = cache_dir / stable_cache_name(pdf_url, ".pdf")
    if pdf_path.exists() and pdf_path.stat().st_size > 0:
        return pdf_path

    request = Request(pdf_url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout, context=build_ssl_context()) as response:
            pdf_path.write_bytes(response.read())
        return pdf_path
    except (HTTPError, URLError, TimeoutError):
        return None


def extract_pdf_text_with_pypdf(pdf_path: Path, pages: int) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""

    try:
        reader = PdfReader(str(pdf_path))
        chunks = []
        for page in reader.pages[:pages]:
            chunks.append(page.extract_text() or "")
        return "\n".join(chunks)
    except Exception:
        return ""


def extract_pdf_text_with_pdftotext(pdf_path: Path, pages: int) -> str:
    try:
        result = subprocess.run(
            ["pdftotext", "-f", "1", "-l", str(pages), "-layout", str(pdf_path), "-"],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        return result.stdout
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return ""


def extract_pdf_first_pages_text(pdf_path: Path, pages: int = 2) -> str:
    return extract_pdf_text_with_pypdf(pdf_path, pages) or extract_pdf_text_with_pdftotext(pdf_path, pages)


def build_semantic_scholar_evidence(paper: PaperRecord, client: SemanticScholarClient) -> PaperContactEvidence:
    evidence = PaperContactEvidence(paper_key=paper.arxiv_id)
    data = client.fetch_paper_authors(paper)
    if data.get("errors"):
        evidence.errors.extend(str(item) for item in data["errors"])

    for author in data.get("data", []) or []:
        name = str(author.get("name", "")).strip()
        if not name:
            continue
        key = normalize_person_name(name)
        affiliations = [str(item).strip() for item in author.get("affiliations") or [] if str(item).strip()]
        if affiliations:
            evidence.author_affiliations[key] = "; ".join(affiliations[:3])
        if author.get("url"):
            evidence.author_urls[key] = str(author["url"])
    if evidence.author_affiliations or evidence.author_urls:
        evidence.sources.append("semantic_scholar")
    return evidence


def build_pdf_evidence(paper: PaperRecord, cache_dir: Path, pages: int) -> PaperContactEvidence:
    evidence = PaperContactEvidence(paper_key=paper.arxiv_id)
    pdf_path = download_pdf(paper.pdf_url, cache_dir)
    if not pdf_path:
        return evidence
    text_path = cache_dir / stable_cache_name(paper.pdf_url, f".p{pages}.txt")
    if text_path.exists():
        text = text_path.read_text(encoding="utf-8", errors="replace")
    else:
        text = extract_pdf_first_pages_text(pdf_path, pages=pages)
        text_path.write_text(text or "", encoding="utf-8")
    evidence.pdf_text = text or ""
    evidence.emails = extract_emails(text)
    evidence.institution_lines = extract_institution_lines(text)
    if evidence.emails or evidence.institution_lines:
        evidence.sources.append("pdf_first_pages")
    return evidence


def merge_evidence(base: PaperContactEvidence, extra: PaperContactEvidence) -> PaperContactEvidence:
    for email in extra.emails:
        if email not in base.emails:
            base.emails.append(email)
    base.author_affiliations.update({k: v for k, v in extra.author_affiliations.items() if v})
    base.author_emails.update({k: v for k, v in extra.author_emails.items() if v})
    base.author_urls.update({k: v for k, v in extra.author_urls.items() if v})
    for line in extra.institution_lines:
        if line not in base.institution_lines:
            base.institution_lines.append(line)
    for source in extra.sources:
        if source not in base.sources:
            base.sources.append(source)
    base.errors.extend(extra.errors)
    if extra.pdf_text and not base.pdf_text:
        base.pdf_text = extra.pdf_text
    return base


def collect_paper_evidence(
    paper: PaperRecord,
    cache_dir: Path,
    pages: int,
    enable_semantic_scholar: bool = True,
    enable_pdf: bool = True,
) -> PaperContactEvidence:
    http = HttpJsonClient()
    evidence = PaperContactEvidence(paper_key=paper.arxiv_id)
    if enable_semantic_scholar:
        evidence = merge_evidence(evidence, build_semantic_scholar_evidence(paper, SemanticScholarClient(http)))
    if enable_pdf:
        evidence = merge_evidence(evidence, build_pdf_evidence(paper, cache_dir=cache_dir, pages=pages))
    return evidence


def unique_papers(candidates: list[AuthorCandidate]) -> list[PaperRecord]:
    by_key: dict[str, PaperRecord] = {}
    for candidate in candidates:
        by_key.setdefault(candidate.paper.arxiv_id, candidate.paper)
    return list(by_key.values())


def apply_evidence_to_candidate(candidate: AuthorCandidate, evidence: PaperContactEvidence) -> None:
    key = normalize_person_name(candidate.name)
    if not candidate.affiliation and evidence.author_affiliations.get(key):
        candidate.affiliation = evidence.author_affiliations[key]

    if not candidate.contact:
        specific_email = evidence.author_emails.get(key)
        if specific_email:
            candidate.contact_type = "邮箱"
            candidate.contact = specific_email
            candidate.info_status = "待查人脉库"
            candidate.needs_review = bool(not candidate.affiliation)
        else:
            matched = [email for email in evidence.emails if email_matches_author(email, candidate.name)]
            if matched:
                candidate.contact_type = "邮箱"
                candidate.contact = matched[0]
                candidate.info_status = "待查人脉库"
                candidate.needs_review = bool(not candidate.affiliation)
            elif len(evidence.emails) == 1 and len(candidate.paper.authors) == 1:
                candidate.contact_type = "邮箱"
                candidate.contact = evidence.emails[0]
                candidate.info_status = "待确认邮箱归属"
                candidate.needs_review = True
            elif evidence.emails:
                candidate.candidate_reason = (
                    f"{candidate.candidate_reason} Paper-level email(s) found but not safely matched: {', '.join(evidence.emails[:3])}."
                ).strip()

    is_candidate, score, reason = score_candidate_name(candidate.name, candidate.affiliation, candidate.contact)
    candidate.likely_chinese_name_candidate = is_candidate
    candidate.candidate_score = max(candidate.candidate_score, score)
    if reason and reason not in candidate.candidate_reason:
        candidate.candidate_reason = f"{candidate.candidate_reason} {reason}".strip()

    if not candidate.affiliation and evidence.institution_lines:
        candidate.candidate_reason = (
            f"{candidate.candidate_reason} PDF institution hints: {' | '.join(evidence.institution_lines[:2])}."
        ).strip()


def enrich_contacts_fast(
    candidates: list[AuthorCandidate],
    cache_dir: Path = Path("cache/contact_finder"),
    pages: int = 2,
    max_workers: int = 6,
    enable_semantic_scholar: bool = True,
    enable_pdf: bool = True,
    resolve_with_gpt: bool = False,
    gpt_client: ChatCompletionClient | None = None,
) -> dict[str, PaperContactEvidence]:
    papers = unique_papers(candidates)
    evidence_by_paper: dict[str, PaperContactEvidence] = {}

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                collect_paper_evidence,
                paper,
                cache_dir,
                pages,
                enable_semantic_scholar,
                enable_pdf,
            ): paper
            for paper in papers
        }
        for future in as_completed(futures):
            paper = futures[future]
            try:
                evidence_by_paper[paper.arxiv_id] = future.result()
            except Exception as exc:
                evidence_by_paper[paper.arxiv_id] = PaperContactEvidence(
                    paper_key=paper.arxiv_id,
                    errors=[str(exc)],
                )

    if resolve_with_gpt and gpt_client:
        names_by_paper: dict[str, list[str]] = {}
        for candidate in candidates:
            names_by_paper.setdefault(candidate.paper.arxiv_id, []).append(candidate.name)
        for paper in papers:
            evidence = evidence_by_paper.get(paper.arxiv_id)
            if evidence:
                resolve_contacts_with_llm(paper, evidence, names_by_paper.get(paper.arxiv_id, []), gpt_client)

    for candidate in candidates:
        evidence = evidence_by_paper.get(candidate.paper.arxiv_id)
        if evidence:
            apply_evidence_to_candidate(candidate, evidence)
    return evidence_by_paper






CONTACT_RESOLUTION_PROMPT = """你是一位学术论文作者信息抽取助手。请根据论文标题、作者列表、Semantic Scholar 元数据、PDF 前两页文本和已抽取邮箱，判断每位目标作者的机构和邮箱。
要求：
1. 只输出严格 JSON，不要解释。
2. 不要编造邮箱；邮箱必须来自 provided_emails 或 PDF 文本。
3. 如果只能判断论文整体机构但不能映射到作者，可给 affiliation，email 留空。
4. confidence 使用 0 到 1。
输出格式：{"authors":[{"name":"...","affiliation":"...","email":"...","confidence":0.0,"reason":"..."}]}"""


def resolve_contacts_with_llm(
    paper: PaperRecord,
    evidence: PaperContactEvidence,
    author_names: list[str],
    client: ChatCompletionClient,
) -> None:
    if not evidence.emails and not evidence.institution_lines and not evidence.author_affiliations and not evidence.author_urls:
        return

    payload = {
        "paper_title": paper.title,
        "arxiv_id": paper.arxiv_id,
        "target_authors": author_names,
        "provided_emails": evidence.emails,
        "semantic_scholar_author_urls": evidence.author_urls,
        "institution_hints": evidence.institution_lines,
        "pdf_first_pages_text": evidence.pdf_text[:12000],
    }
    try:
        raw = client.complete(
            [
                {"role": "system", "content": CONTACT_RESOLUTION_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0.1,
            max_tokens=1200,
            response_format={"type": "json_object"},
        )
        parsed = json.loads(raw.strip().strip("`").removeprefix("json").strip())
    except Exception as exc:
        evidence.errors.append(f"LLM contact resolution failed: {exc}")
        return

    provided_emails = set(evidence.emails)
    for author in parsed.get("authors", []) or []:
        name = str(author.get("name", "")).strip()
        if not name:
            continue
        key = normalize_person_name(name)
        affiliation = str(author.get("affiliation", "")).strip()
        email = str(author.get("email", "")).strip().lower()
        if affiliation:
            evidence.author_affiliations[key] = affiliation
        if email and email in provided_emails and (email_matches_author(email, name) or len(paper.authors) == 1):
            evidence.author_emails[key] = email
        elif email and email in provided_emails:
            evidence.errors.append(f"LLM suggested unsafe email mapping skipped: {name} -> {email}")
    if "gpt_contact_resolution" not in evidence.sources:
        evidence.sources.append("gpt_contact_resolution")





