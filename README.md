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
