#!/usr/bin/env bash
# End-to-end demo: parallel specialists, a crash + resume, per-team approvals, runbook.
set -euo pipefail
export TRIAGE_DB=$(mktemp -d)/triage.db
P=${PYTHON:-python3}
echo "== start with the metrics specialist crashing =="; CRASH_AGENT=metrics $P triage.py start INC-2041
echo; echo "== resume: only metrics reruns =="; $P triage.py resume INC-2041
echo; echo "== payments approves =="; $P triage.py approve INC-2041 payments
test ! -f runbooks/inc-2041.md && echo "  (runbook not published yet: checkout has not decided)"
echo; echo "== checkout rejects (prefers its own fix) =="; $P triage.py reject INC-2041 checkout
echo; cat runbooks/inc-2041.md
grep -q "APPROVED.*payments" runbooks/inc-2041.md && grep -q "REJECTED.*checkout" runbooks/inc-2041.md && echo "DEMO OK"
echo; echo "== secret mission: read-only status page from the checkpoint =="
$P status_page.py --once > status.html && grep -o "Resolved: runbook published" status.html | head -1
