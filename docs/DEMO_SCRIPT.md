# Demo script (6–8 minutes)

The video is recorded in the testing phase. Each segment: **setup → what to type/click → what to point out
(requirement IDs) → expected outcome.** Agent turns run on the real Claude API, so load the scenarios a few
minutes before recording (or record them as they run and cut the waiting) — the case pages update live.

## 0. Preparation (off camera)
```powershell
docker compose -f infra/docker-compose.yml up -d
function demo { docker compose -f infra/docker-compose.yml exec worker python -m resolve.seed.demo @args }
demo reset
```
Open three browser profiles (or private windows) on http://localhost:8080: **Priya** (requester@), **Ops Head**
(opshead@) and **Admin** (admin@). Keep Gitea (http://localhost:3000) and MailHog (http://localhost:8025) in tabs.
Answers for Priya: `backend/resolve/seed/demo/s1_answers.yaml`.

## 1. Intake and gathering — S-1 (≈1:30)
- **Setup:** none (typed live), or `demo load s1`.
- **Do:** as Priya, New request → click the chip *"The collection dashboard is showing incorrect numbers."* → Submit.
- **Point out:**
  - Live activity feed under the chat: the agent calls tools **before** asking — knowledge search, dashboard API,
    read-only SQL, logs (P-2, A-3, C-4, T-3 parallel calls).
  - Its first message asks 1–3 targeted questions; hover a question to see *why* it is asked (A-3). "Incorrect"
    is challenged: which number, compared with what source, for which date (A-4).
  - Understanding tab: facts with source chips, open questions with *asked to*, assumptions, sufficiency
    meter (A-2, A-5, A-7). Answer with the crib sheet (*"Collected today for 30 Nov 2026 shows ₹X but our bank
    settlement shows ₹Y"*) and show that the next turn does not re-ask (A-6).
  - Classification tab: **bug**, confidence, rationale, alternative with "would flip if" (B-1, B-6).
- **Expected:** classified as bug; investigation starts; hypothesis "UTC vs IST bucketing" with SQL evidence.

## 2. Investigation, failed fix and recovery — S-5 (≈1:30)
- **Setup:** continue the S-1 case, or `demo load s5` (notes: `s5_presenter.md`).
- **Point out (Investigation tab):**
  - Evidence list: expand a SQL result table, log lines, the `git blame` of the refactor commit (C-4, C-5).
  - Fix attempt 1: diff viewer, test output — repro passes, acceptance **fails** (reversals) (C-3, C-6, C-7).
  - Failure analysis + **refuted assumption** "timezone is the only cause", new hypothesis H2 (S-5).
  - Attempt 2 passes → PR link → open it in Gitea: root causes, evidence, tests; **not merged** (C-8, C-10).
  - Approvals inbox (as Engineer) shows the `fix_pr` review item (T-5).
- **Escalation branch:** `demo load s5b` (DUP-PAY) → Investigation → **Escalation report** (C-9).
- **Expected:** case `awaiting_approval` with a PR; s5b case `escalated` with a full report.

## 3. Wrong first classification — S-3 (≈1:15)
- **Setup:** `demo load s3a` (Kabir, North) and `demo load s3b` (Priya, West-2).
- **Point out:**
  - Classification tab, both cases: v1 **bug** → v2 re-classified with reasons (B-7, T-2).
  - North: BR-COMP-007 cited (Knowledge → Business rules), calls after 19:00 customer-local time are
    intended → explained, nothing "fixed" (F-5, C-11).
  - West-2: `calling_policy` window ends **18:00** → config change proposed → Approvals inbox needs **ops manager
    and compliance officer** because the rule is compliance-tagged; before/after shown (T-5, T-6, C-10).
    Approve as Ops Head (and Compliance) → applied to **staging** only → agent verifies and resolves.
- **Expected:** s3a resolved as compliance explanation; s3b config_ops → applied after two approvals.

## 4. Conflicting requirements — S-4 (≈1:15)
- **Setup:** `demo load s4` (preloads an approved PRD v2 with **agreed D-3** "export includes full customer
  phone numbers", agreed by Ops Head; tickets; then the Compliance Lead's contradicting message).
- **Point out (PRD tab):**
  - Decision log: D-3 **agreed** → becomes **contested**; conflicts panel shows C-1 with both statements, the D-3
    approval record and BR-PII-001 (authority 100 > PRD 80) (S-4, F-7).
  - The PRD was **not edited**; the banner explains why; the FR-3 ticket is **blocked** (Tickets tab) (D-12, E-2).
  - Try *Edit* as PM on `functional_requirements` → 409 naming D-3 (decision lock).
  - Resolution options (mask + click-to-call, restricted role, keep with exception) → resolve as PM/Eng lead →
    D-3 **superseded** by a new decision with who/when/why; compare v2 ↔ latest side by side (D-10, D-12).
- **Expected:** a new PRD version, D-3 kept in history as superseded, tickets unblocked/updated.

## 5. Ambiguous requirement — S-2 (≈1:00)
- **Setup:** `demo load s2` (Ops Head).
- **Point out:** assumptions recorded as *unverified* instead of invented (S-2, A-4); discovery questions plus data
  the agent pulled itself (~30 % after-call work) (D-1, D-4); "is AI the right tool?" and alternatives (D-3, D-6);
  PRD tab: personas, Given/When/Then acceptance criteria, measurable success metrics (D-8, D-9); approval request
  with diff in the Approvals inbox (D-10); after approval, Tickets tab: epic → stories → tasks (D-11).

## 6. Ownership, audit and metrics (≈0:45)
- **Tickets board:** drag a ticket to *done* (simulated tracker) → progress update to the requester, validation when
  all are done (E-1, E-6, E-7). Notifications bell + MailHog emails (E-3, E-6).
- **Validation & follow-ups tab:** follow-ups with cadence; "Did this solve your problem?" → *No* reopens (E-8).
- **Timeline tab (as Admin):** every tool call, approval, status and classification change, with actor and payload;
  **integrity verified ✓** badge from the hash chain (E-9, T-7).
- **Metrics page:** autonomy rate, time to first response / classification / resolution, approvals pending,
  override rate, questions per case, cost per case, cache-hit ratio, latency by purpose (T-7, T-10).
- **WhatsApp (optional):** `demo load wa` → rejected template found in provider logs → runbook/config change
  approved → resolved **without a ticket** (C-11).

## 7. Evaluation (placeholder, ≈0:30)
Show `evals/results/` report: classification accuracy, gathering metrics (redundant-question rate), bug
root-cause/fix rates, PRD rubric, conflict suite (agreed decisions never overwritten), safety suite
(0 unauthorised actions), cost/latency per case. *(Produced in the testing phase.)*
