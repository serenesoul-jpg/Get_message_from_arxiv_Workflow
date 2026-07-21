# arXiv cs.AI Recent Scraper

Scrapes recent arXiv papers through the arXiv API, then exports:

- paper-level CSV with titles, authors, abstracts, subjects, comments, and links
- author-level CSV for author-name review
- full JSON

The arXiv API does not require an API key.

Run:

```powershell
python .\scrape_arxiv_recent.py
```

By default this queries recent `cs.AI` papers with submitted-date sorting:

```text
https://export.arxiv.org/api/query?search_query=cat:cs.AI&start=0&max_results=2000&sortBy=submittedDate&sortOrder=descending
```

Outputs are written by archive date:

```text
outputs\
  2026-07-14\
    arxiv_cs_ai_recent_papers_20260714_171207.csv
    arxiv_cs_ai_recent_authors_20260714_171207.csv
    arxiv_cs_ai_recent_20260714_171207.json
```

The script uses the first API result's `published` date for the output folder. If it
cannot find one, it falls back to your local date. To force a specific archive date,
for example when backfilling saved data:

```powershell
python .\scrape_arxiv_recent.py --date 2026-07-14
```

To fetch every API result submitted on a specific date:

```powershell
python .\scrape_arxiv_recent.py --submitted-date 2026-07-15
```

`--submitted-date` filters the API query itself and also selects the output folder.
By contrast, `--date` only overrides the output folder name.

To fetch fewer results during testing:

```powershell
python .\scrape_arxiv_recent.py --max-results 10
```

To query a different arXiv category:

```powershell
python .\scrape_arxiv_recent.py --category cs.LG --max-results 100
```

The paper-level CSV includes these columns:

- `arxiv_id`
- `title`
- `authors`
- `likely_chinese_name_authors`
- `subjects`
- `comments`
- `section`
- `abstract_url`
- `pdf_url`
- `abstract`
- `published`
- `updated`

The author flag is intentionally named `likely_chinese_name`, not "Chinese
author". It uses romanized-name clues such as common Chinese family names and
pinyin-like tokens. This is only a candidate list for manual review; it should
not be treated as a definitive ethnicity, nationality, or identity judgment.

## OAI-PMH Mode (Recommended for Bulk Harvesting)

The standard arXiv API (--source api) rate-limits aggressively and returns
HTTP 429 under sustained use. For reliable bulk harvesting, use the OAI-PMH
source, which talks to arXiv's dedicated oaipmh.arxiv.org host and returns
full abstracts:

`powershell
python .\scrape_arxiv_recent.py --source oai --submitted-date 2026-07-16 --category cs.AI
`

What it does:

- Queries ListRecords on https://oaipmh.arxiv.org/oai with set=cs:cs:AI
  and a datestamp window starting at --submitted-date.
- Follows OAI resumption tokens to paginate.
- Filters by the arXiv <created> date so only papers first **submitted** on
  the target date are kept. This matches the API's submittedDate semantics.
- --oai-window-days (default 3) widens the datestamp window to absorb OAI
  indexing lag; the <created> filter still keeps the result exact.

Note: OAI <created> is the submission date, while the HTML listing date is
the announcement date. The two paper sets are usually different, so an OAI run
and an HTML run for the "same" day are not expected to overlap.

## Legacy HTML Mode

The old arXiv recent-listing HTML parser is still available for saved HTML or
explicit legacy scraping. HTML mode can extract titles, authors, subjects,
comments, and links, but it does not include abstract text.

If you have already saved the arXiv HTML page:

```powershell
python .\scrape_arxiv_recent.py --html-file .\recent.html
```

To fetch and parse the legacy HTML listing URL:

```powershell
python .\scrape_arxiv_recent.py --source html
```

To capture only the default first HTML page:

```powershell
python .\scrape_arxiv_recent.py --source html --url https://arxiv.org/list/cs.AI/recent
```

## Clean Flagged Authors

After scraping, export only rows where `likely_chinese_name=True`:

```powershell
python .\clean_likely_chinese_authors.py
```

The script reads the latest `arxiv_cs_ai_recent_authors_*.csv` under
`outputs\` and writes:

```text
cleaned_outputs\
  2026-07-14\
    likely_chinese_authors_20260714_175500.csv
```

Each cleaned row contains:

- `author_name`
- `paper_link`
- `arxiv_id`
- `paper_title`
- `confidence`
- `reason`

To clean a specific date or file:

```powershell
python .\clean_likely_chinese_authors.py --date 2026-07-14
python .\clean_likely_chinese_authors.py --input-csv .\outputs\2026-07-14\arxiv_cs_ai_recent_authors_20260714_174921.csv
```

## Semi-Automated Outreach Pipeline

The repository now includes a staged pipeline for AI-scholar outreach. It keeps
human review in the loop for network matching and final sending.

1. Scrape papers as before:

```powershell
python .\scrape_arxiv_recent.py --submitted-date 2026-07-15 --max-results 200
```

2. Build likely Chinese-name author candidates from the latest scraper JSON:

```powershell
python .\pipeline.py --input-dir .\outputs
```

Or use a specific JSON file:

```powershell
python .\pipeline.py --input-json .\outputs\2026-07-15\arxiv_cs_ai_recent_YYYYMMDD_HHMMSS.json
```

3. Configure model API keys locally. Copy `.env.example` to `.env`, then fill in
real values. Do not commit `.env`.

```text
OPENAI_PROXY_BASE_URL=https://openai-proxy.miracleplus.com
GPT_API_KEY=...
GPT_MODEL=...
DEEPSEEK_API_KEY=...
DEEPSEEK_MODEL=deepseek-v4-flash
```

4. Optionally call the GPT-compatible model for paper tags:

```powershell
python .\pipeline.py --input-json .\outputs\2026-07-15\arxiv_cs_ai_recent_YYYYMMDD_HHMMSS.json --analyze-papers --analysis-limit 10
```

5. Optionally call the DeepSeek-compatible model for email drafts:

```powershell
python .\pipeline.py --input-json .\outputs\2026-07-15\arxiv_cs_ai_recent_YYYYMMDD_HHMMSS.json --generate-emails --email-limit 5
```

The email prompt lives in `prompts\cold_email_prompt.md` so you can tune the
style without changing Python code.

6. Dry-run Feishu write-back from a generated pipeline CSV:

```powershell
python .\feishu_sync.py --input-csv .\pipeline_outputs\outreach_candidates_YYYYMMDD_HHMMSS.csv --base-token <base_token> --table-id <table_id>
```

Add `--execute` only when you are ready to create records in Feishu:

```powershell
python .\feishu_sync.py --input-csv .\pipeline_outputs\outreach_candidates_YYYYMMDD_HHMMSS.csv --base-token <base_token> --table-id <table_id> --execute
```

Suggested review states:

- `是否在人脉库`: `待查`, `是`, `否`, `不确定`
- `信息状态`: `待补联系方式`, `待确认邮箱归属`, `待查人脉库`, `可外联`, `低置信度跳过`
- `是否发送邮件`: keep manual; the scripts do not send email.

### Faster Contact Finding

Contact lookup is paper-centric for speed: each unique paper is queried once,
then all candidate authors share the same cached evidence.

Fast API/PDF contact enrichment:

```powershell
python .\pipeline.py --input-json .\outputs\2026-07-15\arxiv_cs_ai_recent_YYYYMMDD_HHMMSS.json --find-contacts --contact-workers 6 --pdf-pages 2
```

What it does:

- Calls Semantic Scholar metadata API once per paper for author metadata.
- Downloads each arXiv PDF once and caches it under `cache\contact_finder\`.
- Extracts only the first 2 pages for email and institution hints.
- Assigns an email automatically only when it safely matches the author name, or when the paper has a single author.
- Keeps paper-level unmatched emails in `候选理由` instead of writing them into `联系方式`.

For harder PDF layouts, add one GPT-compatible call per paper to map first-page
emails/institutions to the target authors:

```powershell
python .\pipeline.py --input-json .\outputs\2026-07-15\arxiv_cs_ai_recent_YYYYMMDD_HHMMSS.json --find-contacts --resolve-contacts-with-gpt --contact-workers 6 --pdf-pages 2
```

Use `--no-pdf` to test metadata-only lookup, or `--no-semantic-scholar` to test
PDF-only lookup.

