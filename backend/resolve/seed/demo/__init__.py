"""Demo tooling (Session 4): `python -m resolve.seed.demo reset | load <scenario> | list`.

Run inside the worker container (it has the DB, the Gitea token and CollectPro access):

    docker compose -f infra/docker-compose.yml exec worker python -m resolve.seed.demo reset
    docker compose -f infra/docker-compose.yml exec worker python -m resolve.seed.demo load s1

`reset` deletes nothing in the platform DB: it starts a new demo epoch (closes open cases with reason
`demo_reset`, cancels their pending approvals/follow-ups/queued jobs, resets the seeded CollectPro config,
removes `resolve/case-*` branches and open PRs in Gitea). Users, knowledge and the audit log are kept.
"""
