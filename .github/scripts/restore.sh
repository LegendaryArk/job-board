#!/usr/bin/env bash
# Load the last published snapshot. Only a missing branch counts as a first run;
# any other failure stops the job, so history is never replaced by accident.
set -euo pipefail
refs=$(git ls-remote origin refs/heads/data)
if [ -z "$refs" ]; then echo "No data branch yet, so this is the first run."; exit 0; fi
git fetch -q --depth 1 origin data
git show FETCH_HEAD:jobs.json.gz > "$RUNNER_TEMP/previous.json.gz"
jobboard snapshot load "$RUNNER_TEMP/previous.json.gz"
