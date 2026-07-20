#!/usr/bin/env python3
"""Generate cold email drafts from author and paper records."""

from __future__ import annotations

import re
from pathlib import Path

from llm_client import ChatCompletionClient, ChatModelConfig
from models import AuthorCandidate, EmailDraft


DEFAULT_PROMPT_PATH = Path("prompts/cold_email_prompt.md")


def first_name(name: str) -> str:
    parts = [part for part in re.split(r"\s+", name.strip()) if part]
    return parts[0] if parts else name.strip()


def load_prompt(path: Path = DEFAULT_PROMPT_PATH) -> str:
    return path.read_text(encoding="utf-8")


def build_email_input(candidate: AuthorCandidate) -> str:
    return (
        f"学者姓名：{candidate.name}\n"
        f"称呼：{first_name(candidate.name)}\n"
        f"所在机构：{candidate.affiliation or '未知机构'}\n"
        f"论文标题：{candidate.paper.title}\n"
        f"论文摘要：{candidate.paper.abstract}\n"
        f"论文链接：{candidate.paper.abstract_url}\n"
    )


def parse_email_draft(raw_text: str) -> EmailDraft:
    text = raw_text.strip()
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    subject = ""

    if lines:
        first_line = lines[0].strip()
        if first_line.startswith("【邮件主题】"):
            subject = first_line.removeprefix("【邮件主题】").strip()
            if not subject and len(lines) > 1:
                subject = lines[1].strip()
        else:
            bracket_match = re.match(r"^【(?P<subject>.+?)】$", first_line)
            subject = bracket_match.group("subject") if bracket_match else first_line
        subject = re.sub(r"^邮件主题[:：]\s*", "", subject).strip()

    body = text
    if lines:
        raw_lines = text.splitlines()
        if raw_lines and raw_lines[0].strip().startswith("【邮件主题】"):
            body = "\n".join(raw_lines[1:]).strip()
        elif raw_lines and (raw_lines[0].strip() == subject or raw_lines[0].strip() == f"【{subject}】"):
            body = "\n".join(raw_lines[1:]).strip()

    return EmailDraft(subject=subject.strip(), body=body, raw_text=text)


def generate_email(
    candidate: AuthorCandidate,
    client: ChatCompletionClient,
    prompt_path: Path = DEFAULT_PROMPT_PATH,
) -> EmailDraft:
    system_prompt = load_prompt(prompt_path)
    user_input = build_email_input(candidate)
    raw_text = client.complete(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"以下是信息：\n【\n{user_input}\n】\n现在请按照格式输出邮件主题和内容"},
        ],
        temperature=0.35,
        max_tokens=1800,
    )
    return parse_email_draft(raw_text)


def build_deepseek_client() -> ChatCompletionClient:
    config = ChatModelConfig.from_env(
        key_env="DEEPSEEK_API_KEY",
        model_env="DEEPSEEK_MODEL",
        default_model="deepseek-chat",
    )
    return ChatCompletionClient(config)

