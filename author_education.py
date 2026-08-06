#!/usr/bin/env python3
"""Public-source education level enrichment for author candidates."""

from __future__ import annotations

import hashlib
import html
import json
import re
import ssl
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
from urllib.request import Request, urlopen

from llm_client import ChatCompletionClient
from models import AuthorCandidate


USER_AGENT = "arxiv-outreach-education-enricher/0.1 (mailto:research@miracleplus.com)"
DUCKDUCKGO_HTML = "https://duckduckgo.com/html/"
ALLOWED_LEVELS = {
    "博士",
    "博士在读",
    "硕士",
    "硕士在读",
    "本科",
    "本科在读",
    "未找到可靠公开信息",
}
UNKNOWN_LEVEL = "未找到可靠公开信息"
UNKNOWN_BASIS = "未检索到与该作者一一对应的可靠公开学历信息。"
EDUCATION_PROMPT = """你是一位学术作者学历信息核验助手。请只根据给定搜索结果和网页摘录判断目标作者的最高学历层次。

要求：
1. 只输出严格 JSON，不要解释。
2. 允许的 education_level 只能是：博士、博士在读、硕士、硕士在读、本科、本科在读、未找到可靠公开信息。
3. 必须确认网页中的人和目标作者是同一个人，优先用邮箱、机构、论文题目、个人主页来匹配。
4. 只看到 professor/researcher/engineer 等职位，不能直接推断为博士。
5. 如果证据来自同名但无法和邮箱/机构/论文对应，输出“未找到可靠公开信息”。
6. basis 用中文或简短英文说明判断依据，并包含来源标题或 URL；不要超过 80 字。
7. confidence 使用 0 到 1。

输出格式：{"education_level":"...","basis":"...","confidence":0.0,"source_url":"..."}"""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


@dataclass
class PageEvidence:
    title: str
    url: str
    snippet: str = ""
    text: str = ""


class SearchResultParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[SearchResult] = []
        self._current_link: dict[str, Any] | None = None
        self._capture_snippet = False
        self._snippet_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: value or "" for key, value in attrs}
        classes = attr_map.get("class", "")
        if tag == "a" and "result__a" in classes:
            self._current_link = {"url": decode_duckduckgo_url(attr_map.get("href", "")), "title_parts": []}
        elif "result__snippet" in classes:
            self._capture_snippet = True
            self._snippet_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._current_link:
            title = normalize_space("".join(self._current_link["title_parts"]))
            url = str(self._current_link["url"]).strip()
            if title and url:
                self.results.append(SearchResult(title=title, url=url))
            self._current_link = None
        elif self._capture_snippet and tag in {"a", "div", "span"}:
            snippet = normalize_space("".join(self._snippet_parts))
            if snippet and self.results and not self.results[-1].snippet:
                self.results[-1].snippet = snippet
            self._capture_snippet = False

    def handle_data(self, data: str) -> None:
        if self._current_link is not None:
            self._current_link["title_parts"].append(data)
        if self._capture_snippet:
            self._snippet_parts.append(data)


class VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        elif data.strip():
            self.text_parts.append(data)

    @property
    def title(self) -> str:
        return normalize_space(" ".join(self.title_parts))

    @property
    def text(self) -> str:
        return normalize_space(" ".join(self.text_parts))


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()


def build_ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def decode_duckduckgo_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(html.unescape(url))
    if parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg", [""])[0]
        return unquote(uddg)
    return html.unescape(url)


def stable_cache_name(value: str, suffix: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{digest}{suffix}"


class EducationSearchClient:
    def __init__(self, timeout: int = 20, retries: int = 2, sleep_seconds: float = 1.0) -> None:
        self.timeout = timeout
        self.retries = retries
        self.sleep_seconds = sleep_seconds

    def get_text(self, url: str) -> tuple[str, str]:
        request = Request(url, headers={"User-Agent": USER_AGENT})
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                with urlopen(request, timeout=self.timeout, context=build_ssl_context()) as response:
                    content_type = response.headers.get("Content-Type", "")
                    if "text/html" not in content_type and "text/plain" not in content_type:
                        return "", ""
                    raw = response.read(800_000)
                decoded = raw.decode("utf-8", errors="replace")
                parser = VisibleTextParser()
                parser.feed(decoded)
                return parser.title, parser.text
            except (HTTPError, URLError, TimeoutError, UnicodeDecodeError) as exc:
                last_error = exc
                if attempt < self.retries:
                    time.sleep(self.sleep_seconds)
        return "", f"fetch_error: {last_error}"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        url = f"{DUCKDUCKGO_HTML}?q={quote_plus(query)}"
        title, text = self.get_text(url)
        if not text and not title:
            return []
        # Re-fetch raw HTML for structured result parsing; get_text intentionally strips tags.
        request = Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urlopen(request, timeout=self.timeout, context=build_ssl_context()) as response:
                raw_html = response.read(600_000).decode("utf-8", errors="replace")
        except (HTTPError, URLError, TimeoutError):
            return []
        parser = SearchResultParser()
        parser.feed(raw_html)
        deduped: list[SearchResult] = []
        seen: set[str] = set()
        for result in parser.results:
            if result.url in seen:
                continue
            seen.add(result.url)
            deduped.append(result)
            if len(deduped) >= max_results:
                break
        return deduped


def build_queries(candidate: AuthorCandidate) -> list[str]:
    name = candidate.name.strip()
    affiliation = candidate.affiliation.strip()
    contact = candidate.contact.strip()
    title = candidate.paper.title.strip()
    queries: list[str] = []
    if contact:
        queries.append(f'"{contact}" education OR PhD OR profile')
    if name and affiliation:
        queries.append(f'"{name}" "{affiliation}" education PhD profile')
    if name and title:
        queries.append(f'"{name}" "{title}"')
    if name:
        queries.append(f'"{name}" academic profile PhD education')
    deduped: list[str] = []
    for query in queries:
        if query not in deduped:
            deduped.append(query)
    return deduped


def gather_public_evidence(
    candidate: AuthorCandidate,
    search_client: EducationSearchClient,
    max_results: int = 6,
    max_pages: int = 5,
) -> list[PageEvidence]:
    search_results: list[SearchResult] = []
    seen_urls: set[str] = set()
    for query in build_queries(candidate):
        for result in search_client.search(query, max_results=max_results):
            if result.url in seen_urls or result.url.lower().endswith(".pdf"):
                continue
            seen_urls.add(result.url)
            search_results.append(result)
            if len(search_results) >= max_results:
                break
        if len(search_results) >= max_results:
            break

    evidence: list[PageEvidence] = []
    for result in search_results[:max_pages]:
        title, text = search_client.get_text(result.url)
        evidence.append(
            PageEvidence(
                title=title or result.title,
                url=result.url,
                snippet=result.snippet,
                text=text[:3500],
            )
        )
    return evidence


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").removeprefix("json").strip()
    return json.loads(cleaned)


def classify_education_with_llm(
    candidate: AuthorCandidate,
    evidence: list[PageEvidence],
    client: ChatCompletionClient,
) -> tuple[str, str]:
    if not evidence:
        return UNKNOWN_LEVEL, UNKNOWN_BASIS

    payload = {
        "target_author": {
            "name": candidate.name,
            "affiliation": candidate.affiliation,
            "contact": candidate.contact,
            "paper_title": candidate.paper.title,
        },
        "sources": [asdict(item) for item in evidence],
    }
    raw = client.complete(
        [
            {"role": "system", "content": EDUCATION_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
        temperature=0.1,
        max_tokens=700,
        response_format={"type": "json_object"},
    )
    parsed = parse_json_object(raw)
    level = str(parsed.get("education_level", "")).strip()
    basis = str(parsed.get("basis", "")).strip()
    source_url = str(parsed.get("source_url", "")).strip()
    try:
        confidence = float(parsed.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0

    if level not in ALLOWED_LEVELS or confidence < 0.65:
        return UNKNOWN_LEVEL, UNKNOWN_BASIS
    if level == UNKNOWN_LEVEL:
        return UNKNOWN_LEVEL, basis or UNKNOWN_BASIS
    if source_url and source_url not in basis:
        basis = f"{basis} 来源: {source_url}"
    return level, basis or UNKNOWN_BASIS


def apply_cached_or_enrich(
    candidate: AuthorCandidate,
    client: ChatCompletionClient,
    search_client: EducationSearchClient,
    cache_dir: Path,
    max_results: int,
) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = "|".join([candidate.name, candidate.affiliation, candidate.contact, candidate.paper.title])
    cache_path = cache_dir / stable_cache_name(key, ".json")
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        candidate.education_level = str(cached.get("education_level", ""))
        candidate.education_evidence = str(cached.get("basis", ""))
        return

    try:
        evidence = gather_public_evidence(candidate, search_client, max_results=max_results)
        level, basis = classify_education_with_llm(candidate, evidence, client)
    except Exception as exc:
        level, basis = UNKNOWN_LEVEL, f"学历查询失败，需人工复核：{exc}"

    candidate.education_level = level
    candidate.education_evidence = basis
    cache_path.write_text(
        json.dumps(
            {
                "education_level": candidate.education_level,
                "basis": candidate.education_evidence,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def enrich_candidate_education(
    candidates: list[AuthorCandidate],
    client: ChatCompletionClient,
    cache_dir: Path = Path("cache/author_education"),
    max_results: int = 6,
    max_workers: int = 4,
) -> None:
    search_client = EducationSearchClient()
    if max_workers <= 1:
        for candidate in candidates:
            apply_cached_or_enrich(candidate, client, search_client, cache_dir, max_results)
        return

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(apply_cached_or_enrich, candidate, client, search_client, cache_dir, max_results)
            for candidate in candidates
        ]
        for future in as_completed(futures):
            future.result()
