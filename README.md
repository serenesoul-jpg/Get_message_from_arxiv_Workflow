# arXiv Scholar Outreach Workflow

一个从 arXiv 抓取近期论文、筛选候选学者、补全联系方式、生成外联邮件，并同步到飞书多维表格的自动化工作流。

## 这套流程做什么

1. 抓取指定日期的 arXiv 论文。
2. 基于名字启发式筛出疑似中文姓名作者。
3. 尝试补全机构、邮箱、公开学历层次和论文信息。
4. 生成个性化冷邮件草稿。
5. 写入飞书表格，供人工复核。

## 快速开始

先做本地产出：

```powershell
python .\run_arxiv_feishu_workflow.py `
  --submitted-date 2026-07-19 `
  --table-name "7.19mapping" `
  --limit 40 `
  --feishu-url "https://eturetech.feishu.cn/wiki/..."
```

写入飞书：

```powershell
python .\run_arxiv_feishu_workflow.py `
  --submitted-date 2026-07-19 `
  --table-name "7.19mapping" `
  --limit 40 `
  --feishu-url "https://eturetech.feishu.cn/wiki/..." `
  --execute
```

不加 `--execute` 只会产出本地 JSON/CSV，不会碰飞书授权。默认会补充公开学历层次；如需加速或临时跳过，可加 `--skip-education`。

如果只想看每日模板，见 [WORKFLOW.md](WORKFLOW.md)。

## 常用脚本

### 1. 抓取 arXiv

```powershell
python .\scrape_arxiv_recent.py --source oai --submitted-date 2026-07-15 --category cs.AI
```

常用参数：

- `--source oai`：推荐，OAI-PMH，摘要更完整。
- `--source api`：适合小批量快速测试。
- `--source html`：兼容旧列表页解析。
- `--submitted-date YYYY-MM-DD`：按提交日期筛选。
- `--category cs.AI`：可换成 `cs.LG`、`cs.CL`、`cs.CV` 等。

输出默认写到 `outputs/<date>/`，包含：

- `arxiv_cs_ai_recent_papers_*.csv`
- `arxiv_cs_ai_recent_authors_*.csv`
- `arxiv_cs_ai_recent_*.json`



### 2. 清洗候选作者

```powershell
python .\clean_likely_chinese_authors.py --date 2026-07-15
```

作用：保留 `likely_chinese_name=True` 的作者候选，输出到清洗后的目录。

### 3. 跑筛选、补全、分析、写邮件

```powershell
python .\pipeline.py --input-dir outputs --find-contacts --analyze-papers --generate-emails
```

常用开关：

- `--find-contacts`：查公开邮箱和机构信息。
- `--resolve-contacts-with-gpt`：用 GPT 辅助把邮箱对应到作者。
- `--analyze-papers`：补研究方向标签和关键词。
- `--generate-emails`：生成邮件主题和正文。
- `--enrich-education`：搜索公开主页/学校页，并保守填写 `学历层次`、`学历依据`。
- `--limit N`：限制候选数量。
- `--analysis-limit N` / `--email-limit N`：限制分析和写信数量。

结果写到 `pipeline_outputs/`。

### 4. 同步到飞书

创建新表：

```powershell
python .\feishu_sync.py --input-csv pipeline.csv --base-token TOKEN --table-id ID --execute
```

更新已有记录：

```powershell
python .\update_feishu_records_from_csv.py --input-csv pipeline.csv --base-token TOKEN --table-id ID --execute
```

默认都是 dry run，只有加 `--execute` 才会真正写入。

## 项目结构

```text
.
├── scrape_arxiv_recent.py
├── clean_likely_chinese_authors.py
├── pipeline.py
├── feishu_sync.py
├── update_feishu_records_from_csv.py
├── run_arxiv_feishu_workflow.py
├── author_screening.py
├── author_enrichment.py
├── contact_finder.py
├── email_generator.py
├── paper_analysis.py
├── llm_client.py
├── models.py
├── prompts/
│   └── cold_email_prompt.md
├── outputs/
├── pipeline_outputs/
├── cache/
├── logs/
├── .env.example
└── WORKFLOW.md
```



## 环境变量

先复制 `.env.example` 到 `.env`，再填写真实值：

```ini
OPENAI_PROXY_BASE_URL=https://XX.com

GPT_API_KEY=replace-with-your-gpt-key
GPT_MODEL=replace-with-your-gpt-model

DEEPSEEK_API_KEY=replace-with-your-deepseek-key
DEEPSEEK_MODEL=deepseek-v4-flash

SEMANTIC_SCHOLAR_API_KEY=
OPENALEX_API_KEY=
```

不要提交 `.env`。

## 隐私说明

以下目录包含抓取数据、邮箱、邮件草稿或调试内容，已在 `.gitignore` 中排除：

- `outputs/`
- `pipeline_outputs/`
- `cache/`
- `logs/`

仓库只保留代码、提示词和文档。

## 关于“疑似中文姓名”

`likely_chinese_name` 只是基于罗马化姓名的启发式候选标记，不代表民族、国籍或身份判断。它只用于人工复核前的初筛。
