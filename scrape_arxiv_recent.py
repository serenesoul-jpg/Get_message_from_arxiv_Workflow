#!/usr/bin/env python3
"""Scrape recent arXiv cs.AI papers and flag likely Chinese romanized names.

The author flag is a name-form heuristic, not an ethnicity or nationality
classifier. Treat flagged names as candidates for manual review.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


DEFAULT_URL = "https://arxiv.org/list/cs.AI/recent?skip=0&show=2000"
DEFAULT_API_URL = "https://export.arxiv.org/api/query"
DEFAULT_CATEGORY = "cs.AI"
DEFAULT_START = 0
DEFAULT_MAX_RESULTS = 2000
USER_AGENT = (
    "Mozilla/5.0 (compatible; arxiv-cs-ai-recent-scraper/1.1; "
    "+https://arxiv.org/help/api)"
)
ARXIV_HEADING_DATE_FORMAT = "%a, %d %b %Y"
ATOM_NS = "http://www.w3.org/2005/Atom"
ARXIV_NS = "http://arxiv.org/schemas/atom"
NS = {"atom": ATOM_NS, "arxiv": ARXIV_NS}
OAI_PMH_NS = "http://www.openarchives.org/OAI/2.0/"
ARXIV_OAI_NS = "http://arxiv.org/OAI/arXiv/"
OAI_NS = {"oai": OAI_PMH_NS, "arxiv": ARXIV_OAI_NS}
DEFAULT_OAI_URL = "https://oaipmh.arxiv.org/oai"
OAI_PAGE_DELAY = 3.0


COMMON_CHINESE_SURNAMES = {
    "ai",
    "bai",
    "bao",
    "cai",
    "cao",
    "chang",
    "chen",
    "cheng",
    "chi",
    "chu",
    "cui",
    "dai",
    "deng",
    "ding",
    "dong",
    "du",
    "duan",
    "fan",
    "fang",
    "fei",
    "feng",
    "fu",
    "geng",
    "gao",
    "gong",
    "gu",
    "guan",
    "guo",
    "han",
    "hao",
    "he",
    "hong",
    "hou",
    "hu",
    "hua",
    "huang",
    "jiang",
    "jia",
    "jin",
    "kang",
    "kong",
    "lai",
    "lei",
    "li",
    "lian",
    "liang",
    "liao",
    "ling",
    "lin",
    "liu",
    "long",
    "lu",
    "luo",
    "ma",
    "mao",
    "meng",
    "mo",
    "ning",
    "nie",
    "ou",
    "ouyang",
    "pan",
    "peng",
    "qian",
    "qin",
    "qiu",
    "ren",
    "sang",
    "shang",
    "shao",
    "shen",
    "shi",
    "song",
    "su",
    "sun",
    "tan",
    "tang",
    "tao",
    "tian",
    "tong",
    "wan",
    "wang",
    "wei",
    "wen",
    "wu",
    "xia",
    "xiang",
    "xiao",
    "xie",
    "xin",
    "xing",
    "xu",
    "xue",
    "yan",
    "yang",
    "yao",
    "ye",
    "yi",
    "yin",
    "ying",
    "yu",
    "yuan",
    "yue",
    "zeng",
    "zhan",
    "zhang",
    "zhao",
    "zheng",
    "zhi",
    "zhong",
    "zhou",
    "zhu",
    "zhuang",
    "zou",
}


PINYINISH_TOKENS = {
    "an",
    "ang",
    "bao",
    "bei",
    "bo",
    "bin",
    "bing",
    "can",
    "chang",
    "chao",
    "chen",
    "cheng",
    "chi",
    "chun",
    "cong",
    "da",
    "dan",
    "dao",
    "de",
    "di",
    "dong",
    "duo",
    "en",
    "fan",
    "fei",
    "feng",
    "gang",
    "geng",
    "guang",
    "gui",
    "guo",
    "hai",
    "han",
    "hao",
    "heng",
    "hong",
    "hua",
    "huan",
    "hui",
    "jian",
    "jiang",
    "jia",
    "jie",
    "jing",
    "jin",
    "jun",
    "kai",
    "kang",
    "ke",
    "lan",
    "lei",
    "li",
    "liang",
    "lin",
    "ling",
    "long",
    "lu",
    "ming",
    "nan",
    "ning",
    "peng",
    "qi",
    "qian",
    "qiang",
    "qing",
    "ran",
    "rong",
    "rui",
    "shan",
    "sheng",
    "shi",
    "shu",
    "shuang",
    "shuai",
    "si",
    "song",
    "tao",
    "tian",
    "ting",
    "wei",
    "wen",
    "xiang",
    "xiao",
    "xin",
    "xing",
    "xuan",
    "xue",
    "yan",
    "yang",
    "yao",
    "ye",
    "yi",
    "ying",
    "yong",
    "you",
    "yu",
    "yuan",
    "yue",
    "yun",
    "ze",
    "zhang",
    "zhen",
    "zheng",
    "zhi",
    "zhong",
    "zhou",
    "zhu",
    "zi",
}


@dataclass
class AuthorFlag:
    name: str
    likely_chinese_name: bool
    confidence: float
    reason: str


@dataclass
class Paper:
    arxiv_id: str
    title: str
    authors: list[str]
    author_flags: list[AuthorFlag]
    subjects: str
    comments: str
    section: str
    abstract_url: str
    pdf_url: str
    abstract: str = ""
    published: str = ""
    updated: str = ""

    @property
    def likely_chinese_authors(self) -> list[str]:
        return [flag.name for flag in self.author_flags if flag.likely_chinese_name]


def validate_archive_date_value(value: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Date must use YYYY-MM-DD format.") from exc


def build_search_query(category: str, submitted_date: str | None) -> str:
    query = f"cat:{category}"
    if submitted_date:
        date_token = submitted_date.replace("-", "")
        query = f"{query} AND submittedDate:[{date_token}0000 TO {date_token}2359]"
    return query


def build_arxiv_api_url(
    api_url: str,
    category: str,
    start: int,
    max_results: int,
    submitted_date: str | None = None,
) -> str:
    query = urlencode(
        {
            "search_query": build_search_query(category, submitted_date),
            "start": start,
            "max_results": max_results,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    separator = "&" if "?" in api_url else "?"
    return f"{api_url}{separator}{query}"


def build_ssl_context(verify_tls: bool) -> ssl.SSLContext:
    if not verify_tls:
        return ssl._create_unverified_context()

    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def fetch_text(url: str, timeout: int, retries: int, sleep_seconds: float, verify_tls: bool) -> str:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    context = build_ssl_context(verify_tls)
    last_error: Exception | None = None

    for attempt in range(1, retries + 1):
        try:
            with urlopen(request, timeout=timeout, context=context) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read().decode(charset, errors="replace")
        except (HTTPError, URLError, TimeoutError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(sleep_seconds)

    raise RuntimeError(f"Failed to fetch {url}: {last_error}") from last_error


def fetch_html(url: str, timeout: int, retries: int, sleep_seconds: float, verify_tls: bool) -> str:
    return fetch_text(url, timeout, retries, sleep_seconds, verify_tls)


def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def normalize_api_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()


def find_atom_text(entry: ET.Element, path: str) -> str:
    node = entry.find(path, NS)
    return normalize_api_text(node.text if node is not None else "")


def extract_div(fragment: str, class_name: str) -> str:
    pattern = re.compile(
        rf"<div\b[^>]*class=(['\"])[^'\"]*\b{re.escape(class_name)}\b[^'\"]*\1[^>]*>"
        rf"(?P<body>.*?)</div>",
        re.IGNORECASE | re.DOTALL,
    )
    match = pattern.search(fragment)
    return match.group("body") if match else ""


def strip_descriptor(value: str) -> str:
    return re.sub(r"^\s*(Title|Authors|Comments|Subjects):\s*", "", value).strip()


def extract_authors(author_fragment: str) -> list[str]:
    authors = [
        clean_text(match.group(1))
        for match in re.finditer(r"<a\b[^>]*>(.*?)</a>", author_fragment, re.I | re.S)
    ]
    if authors:
        return authors

    text = strip_descriptor(clean_text(author_fragment))
    return [part.strip() for part in text.split(",") if part.strip()]


def absolute_arxiv_url(path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return "https://arxiv.org" + path


def extract_arxiv_id(entry_id: str) -> str:
    arxiv_id = entry_id.rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"v\d+$", "", arxiv_id)


def normalize_arxiv_url(url: str) -> str:
    return url.replace("http://arxiv.org/", "https://arxiv.org/", 1)


def extract_pdf_url(entry: ET.Element) -> str:
    for link in entry.findall("atom:link", NS):
        title = link.attrib.get("title", "").lower()
        link_type = link.attrib.get("type", "").lower()
        href = link.attrib.get("href", "")
        if href and (title == "pdf" or link_type == "application/pdf"):
            return normalize_arxiv_url(href)
    return ""


def parse_arxiv_api_entry(entry: ET.Element, category: str) -> Paper:
    entry_id = find_atom_text(entry, "atom:id")
    arxiv_id = extract_arxiv_id(entry_id)
    authors = [
        normalize_api_text(name.text)
        for name in entry.findall("atom:author/atom:name", NS)
        if normalize_api_text(name.text)
    ]
    categories = [
        category_node.attrib.get("term", "").strip()
        for category_node in entry.findall("atom:category", NS)
        if category_node.attrib.get("term", "").strip()
    ]
    comments = find_atom_text(entry, "arxiv:comment")
    published = find_atom_text(entry, "atom:published")
    flags = [flag_likely_chinese_name(author) for author in authors]

    return Paper(
        arxiv_id=arxiv_id,
        title=find_atom_text(entry, "atom:title"),
        authors=authors,
        author_flags=flags,
        subjects="; ".join(categories),
        comments=comments,
        section=f"API: {category} submittedDate desc",
        abstract_url=normalize_arxiv_url(entry_id) or f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=extract_pdf_url(entry),
        abstract=find_atom_text(entry, "atom:summary"),
        published=published,
        updated=find_atom_text(entry, "atom:updated"),
    )


def parse_arxiv_api_feed(feed_xml: str, category: str) -> list[Paper]:
    try:
        root = ET.fromstring(feed_xml)
    except ET.ParseError as exc:
        raise ValueError(f"Failed to parse arXiv API XML: {exc}") from exc

    return [parse_arxiv_api_entry(entry, category) for entry in root.findall("atom:entry", NS)]


def extract_api_date(papers: list[Paper]) -> str:
    if papers and papers[0].published:
        try:
            return datetime.fromisoformat(papers[0].published.replace("Z", "+00:00")).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return datetime.now().strftime("%Y-%m-%d")


def category_to_oai_set(category: str) -> str:
    """Convert an arXiv category (cs.AI) to an OAI-PMH setSpec (cs:cs:AI)."""
    archive, _, subcategory = category.partition(".")
    if not subcategory:
        return archive
    return f"{archive}:{archive}:{subcategory}"


def build_oai_list_records_url(
    base_url: str,
    set_spec: str,
    from_date: str | None,
    until_date: str | None,
    resumption_token: str | None = None,
) -> str:
    # A resumptionToken request may only carry verb + token per OAI-PMH.
    if resumption_token:
        return f"{base_url}?verb=ListRecords&resumptionToken={quote(resumption_token)}"
    params = {"verb": "ListRecords", "metadataPrefix": "arXiv", "set": set_spec}
    if from_date:
        params["from"] = from_date
    if until_date:
        params["until"] = until_date
    return f"{base_url}?{urlencode(params)}"


def parse_oai_author_name(author_node: ET.Element) -> str:
    keyname = (author_node.findtext("arxiv:keyname", "", OAI_NS) or "").strip()
    forenames = (author_node.findtext("arxiv:forenames", "", OAI_NS) or "").strip()
    if forenames and keyname:
        return f"{forenames} {keyname}"
    return keyname or forenames


def parse_oai_record(record: ET.Element, category: str) -> Paper | None:
    metadata = record.find("oai:metadata/arxiv:arXiv", OAI_NS)
    if metadata is None:
        return None

    def text(path: str) -> str:
        return normalize_api_text(metadata.findtext(path, "", OAI_NS))

    arxiv_id = re.sub(r"v\d+$", "", text("arxiv:id").strip())
    if not arxiv_id:
        return None

    authors = [
        name
        for name in (parse_oai_author_name(node) for node in metadata.findall("arxiv:authors/arxiv:author", OAI_NS))
        if name
    ]
    categories = [token.strip() for token in text("arxiv:categories").split() if token.strip()]
    created = text("arxiv:created")
    flags = [flag_likely_chinese_name(author) for author in authors]

    return Paper(
        arxiv_id=arxiv_id,
        title=text("arxiv:title"),
        authors=authors,
        author_flags=flags,
        subjects="; ".join(categories) or category,
        comments=text("arxiv:comments"),
        section=f"OAI-PMH: {category} {category_to_oai_set(category)}",
        abstract_url=f"https://arxiv.org/abs/{arxiv_id}",
        pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
        abstract=text("arxiv:abstract"),
        # OAI <created> is the original arXiv submission date; reuse the
        # published slot so downstream date inference stays consistent.
        published=created,
        updated=text("arxiv:updated"),
    )


def fetch_oai_records(
    base_url: str,
    category: str,
    from_date: str | None,
    until_date: str | None,
    timeout: int,
    retries: int,
    sleep_seconds: float,
    verify_tls: bool,
) -> list[Paper]:
    set_spec = category_to_oai_set(category)
    papers: list[Paper] = []
    resumption_token: str | None = None
    while True:
        url = build_oai_list_records_url(base_url, set_spec, from_date, until_date, resumption_token)
        xml = fetch_text(url, timeout, retries, sleep_seconds, verify_tls)
        root = ET.fromstring(xml)

        error_node = root.find("oai:error", OAI_NS)
        if error_node is not None:
            code = error_node.attrib.get("code", "")
            if code == "noRecordsMatch":
                break
            raise RuntimeError(f"OAI-PMH error {code!r}: {normalize_api_text(error_node.text)}")

        list_records = root.find("oai:ListRecords", OAI_NS)
        if list_records is None:
            break
        for record in list_records.findall("oai:record", OAI_NS):
            parsed = parse_oai_record(record, category)
            if parsed is not None:
                papers.append(parsed)

        rt_node = list_records.find("oai:resumptionToken", OAI_NS)
        resumption_token = normalize_api_text(rt_node.text) if rt_node is not None and rt_node.text else None
        if not resumption_token:
            break
        time.sleep(OAI_PAGE_DELAY)
    return papers


def filter_papers_by_created_date(papers: list[Paper], created_date: str) -> list[Paper]:
    """Keep only papers whose OAI <created> date matches the target submission date."""
    return [paper for paper in papers if paper.published == created_date]


def parse_papers(page_html: str) -> list[Paper]:
    token_re = re.compile(
        r"(?P<section><h3\b[^>]*>.*?</h3>)|"
        r"(?P<entry><dt\b[^>]*>(?P<dt>.*?)</dt>\s*<dd\b[^>]*>(?P<dd>.*?)</dd>)",
        re.IGNORECASE | re.DOTALL,
    )
    abs_re = re.compile(r"href\s*=\s*(['\"])(?P<href>/abs/[^'\"]+)\1", re.I)
    pdf_re = re.compile(r"href\s*=\s*(['\"])(?P<href>/pdf/[^'\"]+)\1", re.I)
    papers: list[Paper] = []
    current_section = ""

    for match in token_re.finditer(page_html):
        if match.group("section"):
            current_section = clean_text(match.group("section"))
            continue

        dt = match.group("dt") or ""
        dd = match.group("dd") or ""
        abs_match = abs_re.search(dt)
        if not abs_match:
            continue

        abs_href = abs_match.group("href")
        arxiv_id = abs_href.removeprefix("/abs/")
        pdf_match = pdf_re.search(dt)

        title = strip_descriptor(clean_text(extract_div(dd, "list-title")))
        author_fragment = extract_div(dd, "list-authors")
        authors = extract_authors(author_fragment)
        comments = strip_descriptor(clean_text(extract_div(dd, "list-comments")))
        subjects = strip_descriptor(clean_text(extract_div(dd, "list-subjects")))
        flags = [flag_likely_chinese_name(author) for author in authors]

        papers.append(
            Paper(
                arxiv_id=arxiv_id,
                title=title,
                authors=authors,
                author_flags=flags,
                subjects=subjects,
                comments=comments,
                section=current_section,
                abstract_url=absolute_arxiv_url(abs_href),
                pdf_url=absolute_arxiv_url(pdf_match.group("href")) if pdf_match else "",
            )
        )

    return papers


def extract_listing_date(page_html: str) -> str:
    """Return the arXiv listing date as YYYY-MM-DD, falling back to local date."""
    h3_match = re.search(r"<h3\b[^>]*>(?P<body>.*?)</h3>", page_html, re.I | re.S)
    if h3_match:
        heading = clean_text(h3_match.group("body"))
        date_match = re.search(r"[A-Z][a-z]{2}, \d{1,2} [A-Z][a-z]{2} \d{4}", heading)
        if date_match:
            try:
                return datetime.strptime(date_match.group(0), ARXIV_HEADING_DATE_FORMAT).strftime(
                    "%Y-%m-%d"
                )
            except ValueError:
                pass

    return datetime.now().strftime("%Y-%m-%d")


def normalize_name_tokens(name: str) -> list[str]:
    asciiish = (
        name.replace(".", " ")
        .replace(",", " ")
        .replace("'", "")
        .replace("`", "")
        .replace("-", " ")
    )
    tokens = re.findall(r"[A-Za-z]+", asciiish)
    return [token.lower() for token in tokens if len(token) > 1]


def flag_likely_chinese_name(name: str) -> AuthorFlag:
    tokens = normalize_name_tokens(name)
    if not tokens:
        return AuthorFlag(name, False, 0.0, "No Latin name tokens to evaluate.")

    first = tokens[0]
    last = tokens[-1]
    given_tokens_if_last_surname = tokens[:-1]
    given_tokens_if_first_surname = tokens[1:]
    surname_hits = [token for token in {first, last} if token in COMMON_CHINESE_SURNAMES]
    pinyin_hits = [token for token in tokens if token in PINYINISH_TOKENS]
    last_name_given_hits = [
        token for token in given_tokens_if_last_surname if token in PINYINISH_TOKENS
    ]
    first_name_given_hits = [
        token for token in given_tokens_if_first_surname if token in PINYINISH_TOKENS
    ]

    if last in COMMON_CHINESE_SURNAMES and len(tokens) >= 2 and last_name_given_hits:
        return AuthorFlag(
            name,
            True,
            0.82,
            (
                f"Last token '{last}' is a common Chinese family name; "
                f"given-name token(s) look pinyin-like: {', '.join(last_name_given_hits)}."
            ),
        )

    if first in COMMON_CHINESE_SURNAMES and len(tokens) >= 2 and first_name_given_hits:
        return AuthorFlag(
            name,
            True,
            0.76,
            (
                f"First token '{first}' is a common Chinese family name; "
                f"given-name token(s) look pinyin-like: {', '.join(first_name_given_hits)}."
            ),
        )

    if surname_hits and len(tokens) == 2:
        return AuthorFlag(
            name,
            False,
            0.52,
            f"Contains common Chinese family-name token(s): {', '.join(sorted(surname_hits))}; insufficient support.",
        )

    if len(pinyin_hits) >= 2:
        return AuthorFlag(
            name,
            False,
            0.48,
            f"Multiple pinyin-like tokens found: {', '.join(sorted(set(pinyin_hits)))}; no clear family-name signal.",
        )

    return AuthorFlag(name, False, 0.0, "No strong Chinese romanized-name signal.")


def papers_to_jsonable(papers: Iterable[Paper]) -> list[dict]:
    rows = []
    for paper in papers:
        row = asdict(paper)
        row["likely_chinese_authors"] = paper.likely_chinese_authors
        rows.append(row)
    return rows


def write_papers_csv(path: Path, papers: list[Paper]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "arxiv_id",
                "title",
                "authors",
                "likely_chinese_name_authors",
                "subjects",
                "comments",
                "section",
                "abstract_url",
                "pdf_url",
                "abstract",
                "published",
                "updated",
            ],
        )
        writer.writeheader()
        for paper in papers:
            writer.writerow(
                {
                    "arxiv_id": paper.arxiv_id,
                    "title": paper.title,
                    "authors": "; ".join(paper.authors),
                    "likely_chinese_name_authors": "; ".join(paper.likely_chinese_authors),
                    "subjects": paper.subjects,
                    "comments": paper.comments,
                    "section": paper.section,
                    "abstract_url": paper.abstract_url,
                    "pdf_url": paper.pdf_url,
                    "abstract": paper.abstract,
                    "published": paper.published,
                    "updated": paper.updated,
                }
            )


def write_authors_csv(path: Path, papers: list[Paper]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "arxiv_id",
                "paper_title",
                "author_name",
                "likely_chinese_name",
                "confidence",
                "reason",
                "abstract_url",
                "abstract",
            ],
        )
        writer.writeheader()
        for paper in papers:
            for flag in paper.author_flags:
                writer.writerow(
                    {
                        "arxiv_id": paper.arxiv_id,
                        "paper_title": paper.title,
                        "author_name": flag.name,
                        "likely_chinese_name": flag.likely_chinese_name,
                        "confidence": f"{flag.confidence:.2f}",
                        "reason": flag.reason,
                        "abstract_url": paper.abstract_url,
                        "abstract": paper.abstract,
                    }
                )


def write_outputs(output_dir: Path, papers: list[Paper], output_date: str) -> tuple[Path, Path, Path]:
    dated_output_dir = output_dir / output_date
    dated_output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    papers_csv = dated_output_dir / f"arxiv_cs_ai_recent_papers_{stamp}.csv"
    authors_csv = dated_output_dir / f"arxiv_cs_ai_recent_authors_{stamp}.csv"
    json_path = dated_output_dir / f"arxiv_cs_ai_recent_{stamp}.json"

    write_papers_csv(papers_csv, papers)
    write_authors_csv(authors_csv, papers)
    json_path.write_text(
        json.dumps(papers_to_jsonable(papers), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return papers_csv, authors_csv, json_path


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Scrape recent arXiv papers through the arXiv API and flag likely "
            "Chinese romanized author names for manual review."
        )
    )
    parser.add_argument(
        "--source",
        choices=["api", "html", "oai"],
        default="api",
        help="Data source. Default: api. Use html for the legacy listing parser; oai for OAI-PMH harvesting.",
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help=f"arXiv API endpoint. Default: {DEFAULT_API_URL}",
    )
    parser.add_argument(
        "--oai-url",
        default=DEFAULT_OAI_URL,
        help=f"OAI-PMH endpoint for --source oai. Default: {DEFAULT_OAI_URL}",
    )
    parser.add_argument(
        "--category",
        default=DEFAULT_CATEGORY,
        help=f"arXiv category query for API mode. Default: {DEFAULT_CATEGORY}",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=DEFAULT_START,
        help=f"First result offset for API mode. Default: {DEFAULT_START}.",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=DEFAULT_MAX_RESULTS,
        help=f"Maximum results for API mode. Default: {DEFAULT_MAX_RESULTS}.",
    )
    parser.add_argument(
        "--submitted-date",
        type=validate_archive_date_value,
        help=(
            "Only fetch papers submitted on this date (API and OAI modes), using YYYY-MM-DD. "
            "The date also becomes the default output folder."
        ),
    )
    parser.add_argument(
        "--oai-window-days",
        type=int,
        default=3,
        help="OAI datestamp window (days after --submitted-date) to absorb indexing lag. Default: 3.",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help=(
            "Legacy HTML source URL for --source html. Default fetches the full recent "
            f"listing with skip=0&show=2000: {DEFAULT_URL}"
        ),
    )
    parser.add_argument("--output-dir", default="outputs", help="Directory for CSV/JSON files.")
    parser.add_argument(
        "--date",
        help=(
            "Archive date folder in YYYY-MM-DD format. "
            "Default: use first API paper published date, parse the HTML listing date, "
            "then fall back to local date."
        ),
    )
    parser.add_argument("--html-file", help="Parse a saved arXiv HTML file instead of fetching.")
    parser.add_argument("--timeout", type=int, default=30, help="Network timeout in seconds.")
    parser.add_argument("--retries", type=int, default=3, help="Fetch retry count.")
    parser.add_argument("--sleep", type=float, default=2.0, help="Seconds between failed retries.")
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification. Use only if local CA setup is broken.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    if args.max_results < 1:
        print("--max-results must be at least 1.", file=sys.stderr)
        return 2
    if args.start < 0:
        print("--start must be 0 or greater.", file=sys.stderr)
        return 2

    if args.insecure:
        print("Warning: TLS certificate verification is disabled.", file=sys.stderr)

    if args.html_file:
        page_html = Path(args.html_file).read_text(encoding="utf-8")
        papers = parse_papers(page_html)
        output_date = args.date or extract_listing_date(page_html)
    elif args.source == "html":
        page_html = fetch_html(args.url, args.timeout, args.retries, args.sleep, not args.insecure)
        papers = parse_papers(page_html)
        output_date = args.date or extract_listing_date(page_html)
    elif args.source == "oai":
        if not args.submitted_date:
            print("--source oai requires --submitted-date to bound the harvest.", file=sys.stderr)
            return 2
        window_until = (
            datetime.strptime(args.submitted_date, "%Y-%m-%d") + timedelta(days=args.oai_window_days)
        ).strftime("%Y-%m-%d")
        oai_papers = fetch_oai_records(
            args.oai_url,
            args.category,
            args.submitted_date,
            window_until,
            args.timeout,
            args.retries,
            args.sleep,
            not args.insecure,
        )
        papers = filter_papers_by_created_date(oai_papers, args.submitted_date)
        if args.max_results:
            papers = papers[: args.max_results]
        output_date = args.date or args.submitted_date
    else:
        api_url = build_arxiv_api_url(
            args.api_url,
            args.category,
            args.start,
            args.max_results,
            args.submitted_date,
        )
        feed_xml = fetch_text(api_url, args.timeout, args.retries, args.sleep, not args.insecure)
        papers = parse_arxiv_api_feed(feed_xml, args.category)
        output_date = args.date or args.submitted_date or extract_api_date(papers)

    if not papers:
        if args.source == "oai":
            source = "arXiv OAI-PMH feed"
        elif args.source == "api" and not args.html_file:
            source = "arXiv API feed"
        else:
            source = "arXiv HTML listing"
        print(f"No papers found in the {source}.", file=sys.stderr)
        return 2

    papers_csv, authors_csv, json_path = write_outputs(Path(args.output_dir), papers, output_date)
    flagged_count = sum(len(paper.likely_chinese_authors) for paper in papers)
    print(f"Parsed papers: {len(papers)}")
    print(f"Flagged likely Chinese romanized author names: {flagged_count}")
    print(f"Archive date: {output_date}")
    print(f"Papers CSV: {papers_csv}")
    print(f"Authors CSV: {authors_csv}")
    print(f"JSON: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
