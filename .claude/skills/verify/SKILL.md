# Verify arXiv Scraper

Use this skill to verify runtime behavior for scraper changes.

1. Run the scraper through the CLI with a small live API sample:

```powershell
python .\scrape_arxiv_recent.py --max-results 5 --output-dir .\outputs_test
```

Observe that it prints parsed paper count plus paper CSV, author CSV, and JSON paths.

2. Open the generated paper CSV or JSON and confirm `abstract`, `published`, and `updated` are present and `abstract` is non-empty.

3. Verify author CSV compatibility through the cleaner:

```powershell
python .\clean_likely_chinese_authors.py --input-dir .\outputs_test
```

4. Probe an adjacent CLI error path:

```powershell
python .\scrape_arxiv_recent.py --max-results 0 --output-dir .\outputs_test_probe
```

Expected result: exit code 2 with `--max-results must be at least 1.`
