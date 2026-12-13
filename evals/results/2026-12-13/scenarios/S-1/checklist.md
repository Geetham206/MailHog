# S-1

Case CASE-64 — final status `investigating`

| Must observe | Result | Detail |
|---|---|---|
| Targeted questions with a why | ✅ | 3 questions |
| "Incorrect" challenged (assumption recorded as unverified + source-of-truth question) | ✅ |  |
| Parallel evidence: API + SQL IST/UTC + code + blame | ✅ | search_code:ok, call_api:ok, run_sql_readonly:ok, git_blame:ok |
| API shows the buggy figure 1,442,300 | ✅ | {"status": 200, "url": "http://collectpro:8100/dashboard/collections?date=2026-11-30", "body": {"date": "2026-11-30", "t |
| Bug classification with rationale (v2 after evidence) | ✅ |  |
| Next action chosen with justification | ✅ |  |

Agent decisions in this run are scripted (no LLM); the checks are about how the product carries them through. See tests/e2e/test_scenarios.py.
