#!/usr/bin/env python3
"""Generate cold email drafts from author and paper records."""

from __future__ import annotations

import re
from pathlib import Path

from llm_client import ChatCompletionClient, ChatModelConfig
from models import AuthorCandidate, EmailDraft


DEFAULT_PROMPT_PATH = Path("prompts/cold_email_prompt.md")
STRICT_TOPICS = {
    "medical": "AI医疗落地",
    "health": "AI医疗落地",
    "finance": "AI金融应用",
    "fintech": "AI金融应用",
    "robot": "具身智能落地",
    "embodied": "具身智能落地",
    "multimodal": "多模态大模型对齐",
    "alignment": "多模态大模型对齐",
    "rlhf": "高效对齐与偏好优化",
    "data": "训练数据工程",
}


def first_name(name: str) -> str:
    parts = [part for part in re.split(r"\s+", name.strip()) if part]
    return parts[0] if parts else name.strip()


def load_prompt(path: Path = DEFAULT_PROMPT_PATH) -> str:
    return path.read_text(encoding="utf-8")


def compact_text(value: str, limit: int) -> str:
    value = " ".join((value or "").split())
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "..."


def infer_focus(candidate: AuthorCandidate) -> str:
    haystack = " ".join(
        [
            candidate.paper.title,
            candidate.paper.abstract,
            " ".join(candidate.paper.research_tags),
            " ".join(candidate.paper.keywords),
        ]
    ).lower()
    for needle, label in STRICT_TOPICS.items():
        if needle in haystack:
            return label
    return "大模型产业落地"


def infer_curiosity(candidate: AuthorCandidate) -> str:
    focus = infer_focus(candidate)
    if "医疗" in focus:
        return "临床可用性与泛化边界"
    if "金融" in focus:
        return "高风险场景下的可靠性"
    if "具身智能" in focus:
        return "复杂环境中的泛化与稳定性"
    if "多模态" in focus:
        return "跨模态对齐的可扩展性"
    if "训练数据" in focus or "合成数据" in focus:
        return "数据工程对模型上限的影响"
    return "面向产业落地的可扩展性"


def build_strict_email_subject(candidate: AuthorCandidate) -> str:
    focus = infer_focus(candidate)
    return f"关于{focus}的交流"


def build_strict_email_body(candidate: AuthorCandidate) -> str:
    first = first_name(candidate.name)
    affiliation = candidate.affiliation or "XX大学/XX实验室"
    title = candidate.paper.title or "你的近期论文"
    focus = infer_focus(candidate)
    curiosity = infer_curiosity(candidate)
    return (
        f"Hi，{first}\n\n"
        "我是Claire，陆奇博士的奇绩创坛研究团队 Member。\n\n"
        f"我关注到你在{affiliation}做过关于{focus}的工作，例如《{title}》这篇paper。"
        f"我们在关注{focus}，你在论文中探索的方向恰好是我们重点研究的领域。\n\n"
        "我最近对于该技术的未来走向有两个假设，希望有机会和你深入讨论：\n\n"
        "1. 这项工作在走向真实应用时，最核心的技术瓶颈是什么？\n\n"
        "2. 如果把这项能力推到产业场景，你认为最先暴露的局限会是什么？\n\n"
        "另外，希望引荐陆奇博士研究团队陆奇博士行研部门人才研究负责人Mark与你认识交流～"
        "他在 GenAI 的模型架构设计、训练数据工程及产业落地方面有着深刻思考！"
        f"一方面想深入了解你最近研究中的核心 Curiosity，比如{curiosity}，做一场深度技术 / Research 交流；"
        "另一方面如果有早期创业、科研合作或资源对接的需求，我们也很乐意提供支持。"
        "同时我们正在搭建面向全球华人顶尖 AI 学者的社区，核心是帮你链接行业资源、科研伙伴与优质机会。\n\n"
        "希望在微信上帮你和Mark拉一个群，交流一下研究发展与长期潜在合作机会，可以扫一下我的微信。"
    )


def render_strict_email(candidate: AuthorCandidate) -> EmailDraft:
    return EmailDraft(
        subject=build_strict_email_subject(candidate),
        body=build_strict_email_body(candidate),
        raw_text="",
    )


def validate_email_draft(draft: EmailDraft, candidate: AuthorCandidate) -> bool:
    body = (draft.body or "").strip()
    subject = (draft.subject or "").strip()
    first = first_name(candidate.name)
    if not subject or not body:
        return False
    if "\n" in subject:
        return False
    if not subject.startswith("关于") or not subject.endswith("的交流"):
        return False
    if "的的" in subject:
        return False
    required = ["我是Claire", "陆奇博士", "奇绩创坛", "Mark", "微信", "Curiosity"]
    if any(token not in body for token in required):
        return False
    if f"Hi，{first}" not in body and f"Hi,{first}" not in body:
        return False
    if "1." not in body or "2." not in body:
        return False
    if body.count("？") + body.count("?") < 2:
        return False
    return True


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
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                f"以下是信息：\n【\n{user_input}\n】\n"
                "请严格按照 prompt 输出，不要解释，不要加标题之外的额外文本。"
            ),
        },
    ]

    raw_text = ""
    for attempt in range(2):
        raw_text = client.complete(messages, temperature=0.2 if attempt == 0 else 0.0, max_tokens=1800)
        draft = parse_email_draft(raw_text)
        if validate_email_draft(draft, candidate):
            return draft
        messages = [
            {"role": "system", "content": system_prompt + "\n\n硬性要求：必须严格遵守模板，输出仅允许包含邮件主题和正文。"},
            {
                "role": "user",
                "content": (
                    f"以下是信息：\n【\n{user_input}\n】\n"
                    "上一次输出未通过格式校验。请按原 prompt 严格重写，确保包含 Hi、两条问题、Mark、微信、Curiosity，"
                    "且不要出现解释性文字或额外段落。"
                ),
            },
        ]

    return render_strict_email(candidate)


def build_deepseek_client() -> ChatCompletionClient:
    config = ChatModelConfig.from_env(
        key_env="DEEPSEEK_API_KEY",
        model_env="DEEPSEEK_MODEL",
        default_model="deepseek-chat",
    )
    return ChatCompletionClient(config)

