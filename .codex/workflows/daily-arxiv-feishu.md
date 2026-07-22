# Daily arXiv Feishu Outreach Workflow

Use this workflow when the user asks to create the daily arXiv outreach mapping table in Feishu.

## Inputs

- `submitted_date`: arXiv submitted date in `YYYY-MM-DD`, for example `2026-07-19`.
- `table_name`: new Feishu table name, for example `7.19mapping`.
- `limit`: candidate row count, usually `40`.
- `feishu_url`: Feishu wiki/base URL for the target bitable.

## Command

Run from the repository root:

```powershell
python .\run_arxiv_feishu_workflow.py --submitted-date <submitted_date> --table-name <table_name> --limit <limit> --feishu-url "<feishu_url>" --execute
```

Example:

```powershell
python .\run_arxiv_feishu_workflow.py --submitted-date 2026-07-19 --table-name 7.19mapping --limit 40 --feishu-url "https://eturetech.feishu.cn/wiki/..." --execute
```

## What The Script Does

1. Resolves the Feishu wiki URL to the underlying bitable token.
2. Scrapes arXiv papers for `submitted_date` using `scrape_arxiv_recent.py`.
3. Runs `pipeline.py` with paper analysis, contact finding, GPT contact resolution, conservative public education lookup, and email generation.
4. Replaces missing reliable emails with `未找到可靠公开邮箱（已查 Semantic Scholar + PDF 前5页）`.
5. Creates a new Feishu table with the full outreach schema.
6. Dry-runs record creation.
7. Writes the records.
8. Reads the Feishu table back and prints verification stats.

## Verification Requirements

Before reporting success, confirm from the script output or read-back JSON:

- Record count is at least `limit`.
- These fields are non-empty for every row:
  - `姓名`
  - `所在机构`
  - `论文链接`
  - `论文标题`
  - `论文摘要`
  - `研究方向标签`
  - `关键词`
  - `联系方式类型`
  - `联系方式`
  - `学历层次`
  - `学历依据`
  - `候选分数`
  - `候选理由`
  - `信息状态`
  - `是否需要人工复核`
  - `邮件主题`
  - `邮件正文`
  - `是否发送邮件`
- Report real email count, not-found email count, and education field completion count.

## User-Facing Summary

After completion, tell the user:

- The new Feishu table link or table ID.
- Source arXiv JSON path.
- Completed CSV path.
- Actual record count.
- Key field completion counts.
- Real email count, not-found email count, and education field completion count.

## Failure Handling

- If network or LLM calls fail with a transient connection error, retry once with lower contact concurrency, for example `--contact-workers 3`.
- If Feishu URL parsing fails, inspect the URL with `lark-cli drive +inspect`.
- If the script runs without `--execute`, it is a dry-run only and will not create the Feishu table.
- Never fabricate emails or education. If no reliable public email is found, keep the not-found placeholder; if no reliable public education source is found, keep `未找到可靠公开信息`.
