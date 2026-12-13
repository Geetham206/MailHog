#!/bin/sh
# Test entrypoint for the collectpro-test image.
#   /repo        = the CollectPro worktree (mounted read-write; results go to /repo/.results)
#   /acceptance  = baked-in acceptance suite
# Env: TEST_SELECTION (optional pytest args for the unit run, default "tests"),
#      INCLUDE_ACCEPTANCE (1/0, default 1).
set -u
mkdir -p /repo/.results
cd /repo
SEL="${TEST_SELECTION:-tests}"
# shellcheck disable=SC2086
pytest -q -p no:cacheprovider $SEL --junitxml=/repo/.results/unit.xml
U=$?
[ "$U" -eq 5 ] && U=0   # 5 = no tests collected for the selection
A=0
if [ "${INCLUDE_ACCEPTANCE:-1}" = "1" ]; then
  cd /acceptance
  pytest -q -p no:cacheprovider /acceptance --junitxml=/repo/.results/acceptance.xml
  A=$?
fi
echo "unit_exit=$U acceptance_exit=$A"
if [ "$U" -ne 0 ] || [ "$A" -ne 0 ]; then exit 1; fi
exit 0
