# Daily arXiv Feishu Workflow

Daily command template:

```powershell
python .\run_arxiv_feishu_workflow.py --submitted-date 2026-07-19 --table-name 7.19mapping --limit 40 --feishu-url "https://eturetech.feishu.cn/wiki/..."
```

You only need to change:

- `--submitted-date`: the arXiv submitted date to scrape.
- `--table-name`: the new Feishu table name.
- `--limit`: how many candidate records to write.
- `--feishu-url`: the target Feishu wiki/base link.
- 默认补充 `学历层次` 和 `学历依据`；如需跳过，命令额外加 `--skip-education`。
- 不加 `--execute` 只生成本地 JSON/CSV，不会写入飞书。

Codex prompt template:

```text
请运行正式 Codex 工作流：Daily arXiv Feishu Outreach Workflow。

参数：
- submitted_date: 2026-07-19
- table_name: 7.19mapping
- limit: 40
- feishu_url: https://eturetech.feishu.cn/wiki/...

请直接执行脚本，完成后读回飞书表验证，并汇报表链接、记录数、关键字段补全统计、真实邮箱数量和未找到邮箱数量。
```

The workflow file for Codex is:

```text
.codex/workflows/daily-arxiv-feishu.md
```
