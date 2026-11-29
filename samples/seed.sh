#!/usr/bin/env bash
# Seed a running API with ten sample contracts, have the AI agent propose
# suggestions (never direct changes) on five of them, waiting for review,
# then load the downloaded corpus (90 real contracts) if it is there.
#
# The store is in memory, so run this after every server restart.
#   ./samples/seed.sh                                  # server at http://localhost:8000
#   BASE_URL=http://localhost:9000 ./samples/seed.sh   # somewhere else
#   CORPUS=0 ./samples/seed.sh                         # only the ten samples
#
# The corpus is not in git: .venv/bin/python scripts/fetch_corpus.py downloads it.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTRACTS="$HERE/contracts"
CORPUS_DIR="$HERE/../data/corpus"

die() {
  echo "seed.sh: $*" >&2
  exit 1
}

# Fail fast with a clear message if the server isn't running.
if ! curl -sf "$BASE_URL/health" > /dev/null; then
  die "No API at $BASE_URL. Start it first: uvicorn app.main:app --reload"
fi

# api METHOD PATH [BODY_FILE]: call the API, print the response body, and stop
# the script with the status and body if the call fails.
api() {
  local method=$1 path=$2 body=${3:-}
  local out status
  out=$(mktemp)
  if [[ -n "$body" ]]; then
    status=$(curl -sS -o "$out" -w '%{http_code}' -X "$method" "$BASE_URL$path" \
      -H 'content-type: application/json' --data-binary "@$body") || { rm -f "$out"; die "$method $path: request failed"; }
  else
    status=$(curl -sS -o "$out" -w '%{http_code}' -X "$method" "$BASE_URL$path") \
      || { rm -f "$out"; die "$method $path: request failed"; }
  fi
  if [[ "$status" != 2* ]]; then
    echo "seed.sh: $method $path returned HTTP $status:" >&2
    cat "$out" >&2
    echo >&2
    rm -f "$out"
    exit 1
  fi
  cat "$out"
  rm -f "$out"
}

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# ---------- 1. Documents ----------

# File name (without .txt) and display label, in the order they are created.
CONTRACT_LIST=(
  "msa:Master Services Agreement"
  "nda:Mutual Non-Disclosure Agreement"
  "sow:Statement of Work No. 1"
  "saas:SaaS Subscription Agreement"
  "dpa:Data Processing Addendum"
  "license:Software License Agreement"
  "consulting:Independent Contractor Agreement"
  "reseller:Reseller Agreement"
  "employment:Employment Offer Letter"
  "lease:Commercial Office Lease"
)

# Document ids are kept in variables named DOC_ID_<name> (bash 3 has no maps).
doc_id() { local var="DOC_ID_$1"; echo "${!var}"; }

printf '%-8s  %-34s  %8s\n' "ID" "TITLE" "CHARS"
for entry in "${CONTRACT_LIST[@]}"; do
  name=${entry%%:*}
  file="$CONTRACTS/$name.txt"
  [[ -f "$file" ]] || die "missing contract file $file"
  # Python builds the JSON so quotes and newlines in the contract are escaped correctly.
  python3 -c 'import json, sys; print(json.dumps({"text": open(sys.argv[1], encoding="utf-8").read()}))' \
    "$file" > "$TMP/body.json"
  api POST /documents "$TMP/body.json" > "$TMP/doc.json"
  id=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["id"])' "$TMP/doc.json")
  printf -v "DOC_ID_$name" '%s' "$id"
  # Title and size as the API reports them, from the document list.
  api GET /documents > "$TMP/list.json"
  python3 -c '
import json, sys
docs = {d["id"]: d for d in json.load(open(sys.argv[1]))}
d = docs.get(sys.argv[2])
if d is None:
    sys.exit("seed.sh: created document %s is missing from GET /documents" % sys.argv[2])
print("%-8s  %-34s  %8d" % (d["id"], d["title"][:34], d["length"]))
' "$TMP/list.json" "$id"
done

# ---------- 2. Agent suggestions ----------

# Each suggestion is anchored on a phrase that must appear exactly once in the
# document. "sub" narrows the edit to part of that phrase; "at": "end" makes it
# an insertion right after the phrase; replacement "" makes it a deletion.
# Offsets are Python string indices (Unicode code points), as the API expects.
cat > "$TMP/specs.json" <<'JSON'
{
  "msa": [
    { "phrase": "pay each invoice in full within thirty (30) days after the date of the invoice",
      "sub": "thirty (30) days",
      "replacement": "forty-five (45) days",
      "note": "Playbook 4.2: payment terms of at least 45 days from invoice." },
    { "phrase": "IN THE TWELVE (12) MONTHS IMMEDIATELY PRECEDING THE EVENT",
      "sub": "TWELVE (12)",
      "replacement": "TWENTY-FOUR (24)",
      "note": "Playbook 7.1: general liability cap of no less than 24 months of fees." },
    { "phrase": "or any breach of this Agreement by Customer.",
      "at": "end",
      "replacement": " Provider shall defend, indemnify and hold harmless Customer and its Affiliates, officers and employees from and against any and all claims, losses, damages, liabilities, costs and expenses, including reasonable attorneys' fees, arising out of Provider's gross negligence, willful misconduct, or breach of Section 7.",
      "note": "Playbook 8.3: indemnities must be mutual; a customer-only indemnity is not acceptable." }
  ],
  "saas": [
    { "phrase": "Provider may increase the Fees at any time upon thirty (30) days' notice to Customer, and the increased Fees apply from the date stated in the notice, including during the current Subscription Term.",
      "replacement": "Provider may increase the Fees only with effect from the start of a Renewal Subscription Term, by giving Customer at least ninety (90) days' written notice before the renewal date, and no increase may exceed five percent (5%) of the Fees for the preceding term.",
      "note": "Playbook 3.4: no price increases during a term; renewal increases capped at 5% with 90 days' notice." },
    { "phrase": "successive periods of thirty-six (36) months",
      "sub": "thirty-six (36) months",
      "replacement": "twelve (12) months",
      "note": "Playbook 5.1: auto-renewal terms may not exceed 12 months." }
  ],
  "dpa": [
    { "phrase": "within five (5) business days after Provider confirms that the Security Incident has occurred",
      "replacement": "without undue delay, and in any event within seventy-two (72) hours after Provider becomes aware of the Security Incident",
      "note": "Playbook 9.3: processors must notify security incidents within 72 hours of becoming aware." },
    { "phrase": "at least ten (10) days' notice before a new Subprocessor",
      "sub": "ten (10) days'",
      "replacement": "thirty (30) days'",
      "note": "Playbook 9.5: at least 30 days' notice of new subprocessors, so there is time to object." }
  ],
  "employment": [
    { "phrase": "7.1 Non-Competition. For a period of twenty-four (24) months after your employment ends for any reason, you will not, anywhere in the United States, work for, advise or have any interest in any business that provides data analytics, data engineering or business intelligence products or services.\n\n",
      "replacement": "",
      "note": "Playbook 12.1: no post-employment non-competes in offer letters; rely on the confidentiality and non-solicitation covenants." }
  ],
  "nda": [
    { "phrase": "for a period of two (2) years after the date of expiry or termination",
      "sub": "two (2) years",
      "replacement": "three (3) years",
      "note": "Playbook 2.3: confidentiality obligations survive for at least 3 years." },
    { "phrase": "which remain subject to this Agreement.",
      "at": "end",
      "replacement": " On the Disclosing Party's request, an officer of the Receiving Party shall certify in writing that the Receiving Party has complied with this Section 5.",
      "note": "Playbook 2.5: require written certification of return or destruction." }
  ]
}
JSON

# Order matters only for the summary.
SUGGEST_FOR=(msa saas dpa employment nda)

for name in "${SUGGEST_FOR[@]}"; do
  id=$(doc_id "$name")
  api GET "/documents/$id" > "$TMP/doc.json"
  # Build the request: find each phrase, check it is unique, compute offsets.
  python3 - "$TMP/doc.json" "$TMP/specs.json" "$name" > "$TMP/suggest.json" <<'PY'
import json, sys

doc = json.load(open(sys.argv[1]))
specs = json.load(open(sys.argv[2]))[sys.argv[3]]
text, name = doc["text"], sys.argv[3]

def fail(msg):
    sys.exit(f"seed.sh: {name}.txt: {msg}")

suggestions = []
for spec in specs:
    phrase = spec["phrase"]
    count = text.count(phrase)
    if count != 1:
        fail(f"anchor phrase must appear exactly once but appears {count} times: {phrase!r}")
    pos = text.index(phrase)
    if spec.get("at") == "end":
        start = end = pos + len(phrase)
    elif "sub" in spec:
        sub = spec["sub"]
        if phrase.count(sub) != 1:
            fail(f"{sub!r} must appear exactly once inside {phrase!r}")
        start = pos + phrase.index(sub)
        end = start + len(sub)
    else:
        start, end = pos, pos + len(phrase)
    suggestions.append({"start": start, "end": end,
                        "replacement": spec["replacement"], "note": spec["note"]})

ordered = sorted(suggestions, key=lambda s: (s["start"], s["end"]))
for a, b in zip(ordered, ordered[1:]):
    if b["start"] < a["end"] or (a["start"] == a["end"] == b["start"]):
        fail(f"suggestions overlap at offsets {a['start']}-{a['end']} and {b['start']}-{b['end']}")

print(json.dumps({
    "baseVersion": doc["version"],
    "author": "redline-agent",
    "authorType": "agent",
    "suggestions": suggestions,
}))
PY
  api POST "/documents/$id/suggestions" "$TMP/suggest.json" > "$TMP/created.json"
  python3 -c '
import json, sys
n = len(json.load(open(sys.argv[1]))["suggestions"])
want = len(json.load(open(sys.argv[2]))["suggestions"])
if n != want:
    sys.exit(f"seed.sh: {sys.argv[3]}: asked for {want} suggestions, API created {n}")
' "$TMP/created.json" "$TMP/suggest.json" "$name"
done

# ---------- 3. Corpus: real contracts from data/corpus/ ----------

# Created after the ten samples, so the samples keep ids doc_1..doc_10.
corpus_files=()
if [[ "${CORPUS:-1}" != 0 && -d "$CORPUS_DIR" ]]; then
  while IFS= read -r f; do corpus_files+=("$f"); done \
    < <(find "$CORPUS_DIR" -name '*.txt' -type f | LC_ALL=C sort)
fi

if [[ "${CORPUS:-1}" == 0 ]]; then
  echo
  echo "Corpus skipped (CORPUS=0)."
elif ((${#corpus_files[@]} == 0)); then
  echo
  echo "No corpus in data/corpus/; seeded the ten samples only."
  echo "To add 90 real contracts: .venv/bin/python scripts/fetch_corpus.py, then rerun this script."
else
  echo
  echo "Loading ${#corpus_files[@]} corpus contracts from data/corpus/ ..."
  for file in "${corpus_files[@]}"; do
    python3 -c 'import json, sys; print(json.dumps({"text": open(sys.argv[1], encoding="utf-8").read()}))' \
      "$file" > "$TMP/body.json"
    api POST /documents "$TMP/body.json" > /dev/null
  done
fi

# ---------- 4. Summary ----------

api GET /documents > "$TMP/list.json"
echo
echo "Seeded $BASE_URL"
python3 -c '
import json, sys
docs = json.load(open(sys.argv[1]))
pending = [d for d in docs if d["pendingSuggestions"]["agent"]]
total = sum(d["pendingSuggestions"]["agent"] for d in pending)
print("  %-34s  %s" % ("TITLE", "PENDING AGENT SUGGESTIONS"))
for d in sorted(pending, key=lambda d: d["title"]):
    print("  %-34s  %d" % (d["title"][:34], d["pendingSuggestions"]["agent"]))
chars = sum(d["length"] for d in docs)
print(f"  {len(docs)} documents ({chars / 1e6:.1f}M characters), "
      f"{total} agent suggestions pending review")
' "$TMP/list.json"

msa=$(doc_id msa)
cat <<EOF

Try:
  curl -s $BASE_URL/documents | python3 -m json.tool
  curl -s $BASE_URL/documents/$msa/suggestions | python3 -m json.tool
  curl -s "$BASE_URL/search?q=30%20days" | python3 -m json.tool
  curl -s "$BASE_URL/search?q=governing%20law&limit=5" | python3 -m json.tool
  curl -s "$BASE_URL/documents/$msa/search?q=confidential%20information" | python3 -m json.tool
EOF
