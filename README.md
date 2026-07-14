# arXiv cs.AI Recent Scraper

Scrapes papers and authors from `https://arxiv.org/list/cs.AI/recent`, then exports:

- paper-level CSV
- author-level CSV
- full JSON

Run:

```powershell
python .\scrape_arxiv_recent.py
```

Outputs are written by arXiv listing date:

```text
outputs\
  2026-07-14\
    arxiv_cs_ai_recent_papers_20260714_171207.csv
    arxiv_cs_ai_recent_authors_20260714_171207.csv
    arxiv_cs_ai_recent_20260714_171207.json
```

The script first tries to parse the date from the arXiv page heading. If it
cannot find one, it falls back to your local date. By default the script
requests `skip=0&show=2000` so it can capture the full recent listing instead
of only the first 50 rows displayed by arXiv.

To capture only the default first page:

```powershell
python .\scrape_arxiv_recent.py --url https://arxiv.org/list/cs.AI/recent
```

To force a specific archive date, for example when backfilling saved HTML:

```powershell
python .\scrape_arxiv_recent.py --date 2026-07-14
```

The author flag is intentionally named `likely_chinese_name`, not "Chinese
author". It uses romanized-name clues such as common Chinese family names and
pinyin-like tokens. This is only a candidate list for manual review; it should
not be treated as a definitive ethnicity, nationality, or identity judgment.

If you have already saved the arXiv HTML page:

```powershell
python .\scrape_arxiv_recent.py --html-file .\recent.html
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
