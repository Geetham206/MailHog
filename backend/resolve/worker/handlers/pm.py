"""Session 3 PM wiring loaded at worker start: approval actions for prd_version / decision /
conflict_resolution (the S2 `approval_decided` handler runs them)."""

from __future__ import annotations

from resolve.pm import approval_actions

approval_actions.register_all()
