# Test findings (testing phase)

Every defect found while running the test layers. Fixes are `fix(<area>): …` commits with a regression test.

| ID | Layer | Symptom | Root cause | Fix / regression test |
|---|---|---|---|---|
| TF-1 | 1 | Every CollectPro HTTP endpoint except `/health` returned 500 (so `call_api` could never work) | `collectpro.logging.log` passed `request_id` both from the context var and from the access-log middleware's explicit keyword → `TypeError` | `fix(sandbox)`: explicit `request_id` wins. `tests/sandbox/test_seed_ground_truth.py::test_collectpro_log_accepts_explicit_request_id`, `::test_live_dashboard_shows_the_buggy_figure`. The Gitea copy of CollectPro still has the old `logging.py` (the repo is only pushed when empty); it does not affect the seeded dashboard bug or any test. |
