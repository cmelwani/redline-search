#!/usr/bin/env bash
# Sample requests: every endpoint, the search -> edit workflow, and each error.
#
# Each step prints the request, the status (checked against what's expected)
# and the response. It creates its own document, so it runs against any server.
#   ./samples/requests.sh                                  # server at http://localhost:8000
#   BASE_URL=http://localhost:9000 ./samples/requests.sh   # somewhere else
# Exits non-zero if any status differs from the expected one, so it doubles as a smoke test.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
RESPONSE="$(mktemp)"
trap 'rm -f "$RESPONSE"' EXIT
FAILURES=0

if ! curl -sf "$BASE_URL/health" > /dev/null; then
  echo "No API at $BASE_URL. Start it first: uvicorn app.main:app --reload" >&2
  exit 1
fi

section() { printf '\n\n=== %s\n' "$1"; }

# request EXPECTED_STATUS METHOD PATH [JSON_BODY]
request() {
  local expected=$1 method=$2 path=$3 body=${4:-}
  printf '\n--- %s %s\n' "$method" "$path"
  local args=(-s -o "$RESPONSE" -w '%{http_code}' -X "$method" "$BASE_URL$path")
  if [ -n "$body" ]; then
    echo "$body"
    args+=(-H 'content-type: application/json' -d "$body")
  fi
  local status
  status=$(curl "${args[@]}")
  if [ "$status" = "$expected" ]; then
    echo "-> $status (as expected)"
  else
    echo "-> $status (EXPECTED $expected)"
    FAILURES=$((FAILURES + 1))
  fi
  python3 -m json.tool < "$RESPONSE"
}

# Read a field from the last response:  field id   /   field hits.0.matchedText
field() {
  python3 -c '
import json, sys
value = json.load(open(sys.argv[1]))
for key in sys.argv[2].split("."):
    value = value[int(key)] if key.isdigit() else value[key]
print(value)' "$RESPONSE" "$1"
}


section "1. Health check"
request 200 GET /health


section "2. Create a document"
request 201 POST /documents \
  '{"text": "The Customer shall pay the Customer fee within 30 days. Either party may terminate on 30 days'"'"' notice."}'
DOC=$(field id)


section "3. Read it"
request 200 GET "/documents/$DOC"


section "4. Search (all documents, or a chosen set with documentIds)"
request 200 GET "/search?q=30%20days&documentIds=$DOC"


section "5. Search one document, paginated"
request 200 GET "/documents/$DOC/search?q=customer&limit=1&offset=1"


section "6. Apply a batch of changes (all-or-nothing): context, range, and occurrence \"all\""
request 201 POST "/documents/$DOC/changes" '{
  "baseVersion": 1,
  "author": "redline-agent",
  "authorType": "agent",
  "reason": "Playbook: 45-day payment terms; party renamed",
  "changes": [
    {"target": {"text": "30 days", "context": "within 30 days."}, "replacement": "45 days"},
    {"target": {"start": 0, "end": 3}, "replacement": "This"},
    {"target": {"text": "Customer", "occurrence": "all"}, "replacement": "Client"}
  ]
}'


section "7. History: one entry per version, with what changed, why, and by whom (authorType agent or human)"
request 200 GET "/documents/$DOC/changes"


section "8. The agent workflow: search, then send the hit back as a change"
request 200 GET "/documents/$DOC/search?q=30%20days"
# Build the change from the first hit. Python writes the JSON, so a matchedText
# containing quotes or a line break (e.g. "30\ndays") is still escaped correctly.
CHANGE=$(python3 -c '
import json, sys
hit = json.load(open(sys.argv[1]))["hits"][0]
print(json.dumps({
    "baseVersion": hit["version"],
    "author": "redline-agent",
    "authorType": "agent",
    "changes": [{"target": {"text": hit["matchedText"], "occurrence": hit["occurrence"]},
                 "replacement": "60 days"}],
}, indent=2))' "$RESPONSE")
request 201 POST "/documents/$DOC/changes" "$CHANGE"


section "9. Errors: 400 INVALID_PAYLOAD (missing baseVersion)"
request 400 POST "/documents/$DOC/changes" \
  '{"changes": [{"target": {"text": "Client"}, "replacement": "Buyer"}]}'

section "10. Errors: 400 INVALID_PAYLOAD (occurrence and context together)"
request 400 POST "/documents/$DOC/changes" \
  '{"baseVersion": 3, "changes": [{"target": {"text": "Client", "occurrence": 1, "context": "the Client fee"}, "replacement": "Buyer"}]}'

section "10b. Errors: 400 INVALID_PAYLOAD (authorType must be \"agent\" or \"human\")"
request 400 POST "/documents/$DOC/changes" \
  '{"baseVersion": 3, "authorType": "robot", "changes": [{"target": {"text": "Client", "occurrence": 1}, "replacement": "Buyer"}]}'

section "11. Errors: 400 INVALID_PAYLOAD (search query with no words)"
request 400 GET "/search?q=%21%21%21"

section "12. Errors: 404 DOCUMENT_NOT_FOUND"
request 404 GET /documents/doc_missing

section "13. Errors: 409 VERSION_CONFLICT (baseVersion is stale)"
request 409 POST "/documents/$DOC/changes" \
  '{"baseVersion": 1, "changes": [{"target": {"text": "Client", "occurrence": 1}, "replacement": "Buyer"}]}'

section "14. Errors: 422 AMBIGUOUS_MATCH (lists each match with context to retry with)"
request 422 POST "/documents/$DOC/changes" \
  '{"baseVersion": 3, "changes": [{"target": {"text": "Client"}, "replacement": "Buyer"}]}'

section "15. Errors: 422 TEXT_NOT_FOUND (case-sensitive: \"client\" is not \"Client\")"
request 422 POST "/documents/$DOC/changes" \
  '{"baseVersion": 3, "changes": [{"target": {"text": "client"}, "replacement": "buyer"}]}'

section "16. Errors: 422 OVERLAPPING_CHANGES"
request 422 POST "/documents/$DOC/changes" \
  '{"baseVersion": 3, "changes": [
     {"target": {"text": "Client shall"}, "replacement": "Buyer must"},
     {"target": {"text": "shall pay"}, "replacement": "must pay"}]}'

section "17. Errors: 422 INVALID_RANGE"
request 422 POST "/documents/$DOC/changes" \
  '{"baseVersion": 3, "changes": [{"target": {"start": 0, "end": 99999}, "replacement": "x"}]}'


section "Done"
if [ "$FAILURES" -eq 0 ]; then
  echo "Every status matched what was expected."
else
  echo "$FAILURES request(s) returned an unexpected status." >&2
  exit 1
fi