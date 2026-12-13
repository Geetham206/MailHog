# Test findings (testing phase)

Every defect found while running the test layers. Fixes are `fix(<area>): …` commits with a regression test.

| ID | Layer | Symptom | Root cause | Fix / regression test |
|---|---|---|---|---|
| TF-1 | 1 | Every CollectPro HTTP endpoint except `/health` returned 500 (so `call_api` could never work) | `collectpro.logging.log` passed `request_id` both from the context var and from the access-log middleware's explicit keyword → `TypeError` | `fix(sandbox)`: explicit `request_id` wins. `tests/sandbox/test_seed_ground_truth.py::test_collectpro_log_accepts_explicit_request_id`, `::test_live_dashboard_shows_the_buggy_figure`. The Gitea copy of CollectPro still has the old `logging.py` (the repo is only pushed when empty); it does not affect the seeded dashboard bug or any test. |
| TF-2 | 3 | A client reading right after a write (POST message → read) missed its own write 8/10 times; `POST /cases` → immediate `GET` could 404 | `get_db` is a yield dependency; with FastAPI 0.168's default `request` scope the commit runs **after** the response is sent | `fix(api)`: every `Depends(get_db)` → `Depends(get_db, scope="function")` (commit before the response). `tests/integration/test_api.py::test_write_is_committed_before_response` |
| TF-3 | 3 | `PATCH /prds/{id}/sections/…` returned 500 when the LLM client had no credentials, instead of skipping the conflict check (changelog #43) | `llm.parse/complete` only mapped `anthropic.APIError`; the SDK raises `TypeError` for missing auth before any request | `fix(llm)`: map client-configuration errors to `LLMFatalError`. `tests/unit/test_llm_errors.py::test_missing_credentials_maps_to_fatal`, `tests/integration/test_api.py::test_prd_patch_unlocked_creates_version_and_diff` |
