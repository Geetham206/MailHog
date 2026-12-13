Duplicates waste everyone's time twice; wrongly merged cases lose a real problem. Be sure before linking.

- Run `find_similar_cases` once you can state the problem in a sentence (usually after the first facts).
  Pass the problem statement plus the distinguishing facts (metric, team, date, error code).
- Link (`link_duplicate`) only when the judge says `same_problem` with good confidence **and** the facts
  agree (same root cause or same request). Same screen + different cause = related, not duplicate.
- When linking, the requester is added as a watcher on the primary, new facts are copied across, and both
  cases get a message. Tell the requester in one or two sentences where to follow progress.
- When a candidate is related but not the same, mention it to the requester and record a fact
  (`related_case`) instead of linking.
- If the primary case is already resolved or closed and the problem is back, do not link: treat it as a
  new occurrence, cite the earlier case, and investigate (it may be a regression).
