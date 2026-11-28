#!/usr/bin/env bash
# Seed a running API with three sample contracts, plus one agent redline on the MSA.
#
# The store is in memory, so run this after every server restart.
#   ./samples/seed.sh                                  # server at http://localhost:8000
#   BASE_URL=http://localhost:9000 ./samples/seed.sh   # somewhere else
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Fail fast with a clear message if the server isn't running.
if ! curl -sf "$BASE_URL/health" > /dev/null; then
  echo "No API at $BASE_URL. Start it first: uvicorn app.main:app --reload" >&2
  exit 1
fi

# Print one field of the JSON on stdin:  ... | json_field id
json_field() {
  python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}

# Create a document from a text file and print its id.
# Python builds the JSON so quotes and newlines in the contract are escaped correctly.
create_document() {
  python3 -c 'import json, sys; print(json.dumps({"text": open(sys.argv[1]).read()}))' "$1" \
    | curl -sS --fail-with-body -X POST "$BASE_URL/documents" \
        -H 'content-type: application/json' -d @- \
    | json_field id
}

msa=$(create_document "$HERE/contracts/msa.txt")
nda=$(create_document "$HERE/contracts/nda.txt")
sow=$(create_document "$HERE/contracts/sow.txt")

# One agent redline on the MSA (version 1 -> 2), so history has something to show.
curl -sS --fail-with-body -X POST "$BASE_URL/documents/$msa/changes" \
  -H 'content-type: application/json' -d @- > /dev/null <<'JSON'
{
  "baseVersion": 1,
  "author": "redline-agent",
  "authorType": "agent",
  "reason": "Playbook: 45-day payment terms; liability cap of 24 months of fees",
  "changes": [
    { "target": { "text": "within 30 days of receipt" },
      "replacement": "within 45 days of receipt" },
    { "target": { "text": "twelve (12) months before the claim" },
      "replacement": "twenty-four (24) months before the claim" }
  ]
}
JSON

cat <<EOF
Seeded $BASE_URL
  $msa  Master Services Agreement   (version 2: agent redline applied)
  $nda  Mutual NDA                  (version 1)
  $sow  Statement of Work No. 1     (version 1)

Try:
  curl -s $BASE_URL/documents/$msa | python3 -m json.tool
  curl -s $BASE_URL/documents/$msa/changes | python3 -m json.tool
EOF