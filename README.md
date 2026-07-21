# arXiv Scholar Outreach Workflow

End-to-end pipeline that scrapes recent arXiv papers, identifies likely Chinese-heritage scholars, enriches their contact info, drafts personalized cold emails, and syncs everything into Feishu Base for team review.

## Quick Start

``powershell
# One-command daily workflow (scrape -> pipeline -> Feishu)
python run_arxiv_feishu_workflow.py 
  --submitted-date 2026-07-19 
  --table-name "7.19mapping" 
  --limit 40 
  --feishu-url "https://eturetech.feishu.cn/wiki/..." 
  --execute
``

Remove --execute for a dry run. See [WORKFLOW.md](WORKFLOW.md) for the full daily-template and Codex prompt.

## Pipeline Stages

### 1. Scrape arXiv Papers

`powershell
python scrape_arxiv_recent.py --source oai --submitted-date 2026-07-15 --category cs.AI
`

| Source | Flag | When to use |
|--------|------|-------------|
| **OAI-PMH** | --source oai | Bulk harvesting, full abstracts, no rate-limit (recommended) |
| API | --source api | Quick tests, small batches |
| HTML | --source html | Legacy, no abstracts |

Key flags: --max-results, --oai-window-days, --date (override output folder), --category cs.LG.

Output goes to outputs/<category>/<date>/ as three files per run:

- rxiv_cs_ai_recent_papers_YYYYMMDD_HHMMSS.csv — paper rows
- rxiv_cs_ai_recent_authors_YYYYMMDD_HHMMSS.csv — author rows
- rxiv_cs_ai_recent_YYYYMMDD_HHMMSS.json — full JSON

### 2. Clean Author Candidates

`powershell
python clean_likely_chinese_authors.py --date 2026-07-15
`

Filters author rows where likely_chinese_name=True into outputs/cleaned/<date>/.

### 3. Pipeline — Screen, Enrich, Analyze, Draft

`powershell
python pipeline.py --input-dir outputs --find-contacts --analyze-papers --generate-emails
`

| Step | Flag | What it does |
|------|------|--------------|
| Screen | (default) | Score and filter likely Chinese-name candidates |
| Contact enrichment | --find-contacts | Semantic Scholar API + PDF first-page extraction |
| GPT contact resolve | --resolve-contacts-with-gpt | One GPT call per paper to map emails to authors |
| Paper analysis | --analyze-papers | Fill research-direction tags and keywords via GPT |
| Email drafting | --generate-emails | Generate personalized cold-email drafts via DeepSeek |

Contact tuning: --contact-workers 6, --pdf-pages 2, --no-pdf, --no-semantic-scholar.

Results go to pipeline_outputs/outreach/ as CSV + JSON pairs.

### 4. Sync to Feishu Base

`powershell
# Create new records
python feishu_sync.py --input-csv pipeline.csv --base-token TOKEN --table-id ID --execute

# Update existing records
python update_feishu_records_from_csv.py --input-csv pipeline.csv --base-token TOKEN --table-id ID --execute
`

Omit --execute for a dry run.

## Project Structure

`
.
├── scrape_arxiv_recent.py       # Step 1: arXiv scraper (API / OAI-PMH / HTML)
├── clean_likely_chinese_authors.py  # Step 2: filter flagged authors
├── pipeline.py                  # Step 3: screen → enrich → analyze → draft
├── feishu_sync.py               # Step 4a: create Feishu records
├── update_feishu_records_from_csv.py  # Step 4b: update Feishu records
├── run_arxiv_feishu_workflow.py # One-command runner for all steps
│
├── author_screening.py          # Candidate scoring logic
├── contact_finder.py            # API + PDF contact enrichment
├── author_enrichment.py         # Basic author contact helpers
├── email_generator.py           # Cold email drafting via LLM
├── paper_analysis.py            # LLM-assisted paper tagging
├── llm_client.py                # OpenAI-compatible Chat Completions client
├── models.py                    # Shared data structures
│
├── prompts/
│   └── cold_email_prompt.md     # Editable email-draft prompt
│
├── outputs/                     # Scraper output (git-ignored)
│   ├── cs_ai/                   # cs.AI papers, dated subdirs
│   ├── cs_cl/                   # cs.CL papers
│   ├── cs_cv/                   # cs.CV papers
│   ├── cs_lg/                   # cs.LG papers
│   ├── cleaned/                 # Filtered author candidates
│   ├── probes/                  # Debug / probe runs
│   │   ├── date/
│   │   ├── html/
│   │   └── oai/
│   └── test/                    # Test runs
│
├── pipeline_outputs/            # Pipeline results (git-ignored)
│   ├── outreach/                # Candidate CSV + JSON
│   ├── feishu/                  # Feishu mapping & payload files
│   └── feishu_record_updates/   # Per-record update payloads
│
├── cache/                       # Downloaded PDFs, debug (git-ignored)
├── logs/                        # Runtime logs (git-ignored)
│
├── .env.example                 # Environment variable template
├── .gitignore
├── WORKFLOW.md                  # Daily-run template & Codex prompt
└── README.md
`

## Environment Setup

Copy .env.example to .env and fill in real values:

`ini
OPENAI_PROXY_BASE_URL=https://openai-proxy.miracleplus.com

# Paper understanding / extraction model
GPT_API_KEY=...
GPT_MODEL=...

# Cold email drafting model
DEEPSEEK_API_KEY=...
DEEPSEEK_MODEL=deepseek-v4-flash

# Optional — Semantic Scholar works without a key at lower rate limits
SEMANTIC_SCHOLAR_API_KEY=
OPENALEX_API_KEY=
`

Never commit .env.

## Privacy & .gitignore

The following directories are excluded from Git because they contain personal data (scholar emails, email drafts, contact details):

- outputs/ — scraped papers and author info
- pipeline_outputs/ — outreach candidates with emails and drafts
- cache/ — downloaded PDFs and extracted contact text
- logs/ — runtime logs

Only code, prompts, and documentation are tracked in the repository.

## A Note on "Likely Chinese Name"

The likely_chinese_name flag uses romanized-name heuristics (common Chinese family names, pinyin-like tokens). It produces a **candidate list for manual review**, not a definitive ethnicity, nationality, or identity judgment.
