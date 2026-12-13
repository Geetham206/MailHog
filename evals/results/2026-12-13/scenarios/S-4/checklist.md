# S-4

Case CASE-71 — final status `in_delivery`

| Must observe | Result | Detail |
|---|---|---|
| Conflict raised against agreed D-3 | ✅ | [{'status': 'open', 'code': 'D-3', 'dstatus': 'contested'}] |
| PRD content not edited (only the decision status is versioned) | ✅ | v2 → v3 |
| D-3 contested | ✅ |  |
| Dependent ticket blocked | ✅ | RES-53:in_progress, RES-54:in_progress, RES-55:todo, RES-56:blocked |
| Options proposed | ✅ | 3 options |
| On resolution D-3 superseded and still visible | ✅ | [{'code': 'D-1', 'status': 'agreed', 'statement': 'Exports are CSV and XLSX, generated on demand from the Reports page.'}, {'code': 'D-2', 'status': 'agreed', 'statement': "An export is limited to the requesting user's team allocation."}, {'code': 'D-3', 'status': 'superseded', 'statement': 'The exp |
| A new decision replaces it | ✅ |  |
| New PRD version created | ✅ |  |

Agent decisions in this run are scripted (no LLM); the checks are about how the product carries them through. See tests/e2e/test_scenarios.py.
