#!/usr/bin/env bash
# Self-test for the blob-store step's writes (publish-chart.yaml, "[store]"). Local: no network. It reads store_once()
# and store_chart() out of the workflow, so it tests the bytes callers run, against a stub `gh` that keeps releases in a
# folder and can fail as GitHub does (HTTP 500 before the write, or after the write has landed), a stub `curl` that
# serves that folder, and a `sleep` that only counts.
set -u
WF="${1:-$(dirname "$0")/../../.github/workflows/publish-chart.yaml}"
block="$(sed -n '/# \[store\]/,/# \[\/store\]/p' "$WF" | sed 's/^          //')"
[ -n "$block" ] || { echo "FAIL: [store] block not found in $WF"; exit 1; }
eval "$block"

W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
STORE=o/store SRC=o/me TAG=1.0.0 RELEASES_BASE=https://store me=o/me stored="$W/stored"
canon() { tr '[:upper:]' '[:lower:]' <<< "$1"; }
sleep() { echo "sleep $1" >> "$W/calls"; }
curl() { # -o FILE ... URL
  local out="" url=""; while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift ;; https://*) url="$1" ;; esac; shift; done
  local b; b="$(basename "$url" .tgz)"
  [ -f "$W/rel/$b/asset" ] && [ "$(cat "$W/rel/$b/draft")" = false ] && cp "$W/rel/$b/asset" "$out"
}
fault() { # the next planned fault for this verb: "before", "after" or nothing
  local f; f="$(grep -m1 -n "^$1 " "$W/faults" 2>/dev/null)" || return 0
  sed -i.bak "${f%%:*}d" "$W/faults"; echo "${f##* }"
}
gh() { # release VERB BASE ...
  local verb="$2" b="$3" f; f="$(fault "$2")"; echo "$verb" >> "$W/calls"
  [ "$f" = before ] && { echo "HTTP 500" >&2; return 1; }
  case "$verb" in
    view) [ -d "$W/rel/$b" ] || return 1; cat "$W/rel/$b/draft" "$W/rel/$b/notes" ;;
    create) [ -d "$W/rel/$b" ] && { echo "a release with the same tag name already exists" >&2; return 1; }
      mkdir -p "$W/rel/$b"; cp "$4" "$W/rel/$b/asset"; echo "from $SRC@$TAG" > "$W/rel/$b/notes"; echo false > "$W/rel/$b/draft" ;;
    upload) cp "$4" "$W/rel/$b/asset" ;;
    edit) echo false > "$W/rel/$b/draft" ;;
  esac
  [ "$f" = after ] && { echo "HTTP 500" >&2; return 1; }
  return 0
}
bad=0
# have <notes> <asset content or -> <draft>: a release that is already in the store
have() { mkdir -p "$W/rel/foo-1.0.0"; echo "$1" > "$W/rel/foo-1.0.0/notes"; [ "$2" = - ] || echo "$2" > "$W/rel/foo-1.0.0/asset"; echo "$3" > "$W/rel/foo-1.0.0/draft"; }
# try <label> <exit> <expected calls> <expected stored content or -> [faults...]
try() {
  local label="$1" want="$2" calls="$3" content="$4" rc got now; shift 4
  : > "$W/calls"; printf '%s\n' "$@" > "$W/faults"; echo new > "$W/foo-1.0.0.tgz"
  store_chart foo-1.0.0 "$W/foo-1.0.0.tgz" > "$W/out" 2>&1; rc=$?
  got="$(tr '\n' ' ' < "$W/calls" | sed 's/ $//')"; now="$(cat "$W/rel/foo-1.0.0/asset" 2>/dev/null || echo -)"
  if [ "$rc" = "$want" ] && [ "$got" = "$calls" ] && [ "$now" = "$content" ] && { [ "$rc" != 0 ] || [ "$(cat "$W/rel/foo-1.0.0/draft")" = false ]; }; then echo "ok   $label"
  else echo "FAIL $label: exit $rc, calls: $got, stored: $now"; cat "$W/out"; bad=$((bad+1)); fi
  rm -rf "$W/rel"
}
try "a new version is created" 0 "view create" new
have "from o/me@1.0.0" new false; try "the same bytes are not written again" 0 "view" new
have "from o/me@1.0.0" old false; try "other bytes of the same owner are replaced" 0 "view upload" new
have "from o/me@1.0.0" - false; try "a release without its package gets it" 0 "view upload" new
have "from o/me@1.0.0" new true; try "a draft that was left over is published" 0 "view upload edit" new
have "from o/other@1.0.0" old false; try "another repository's version is refused, once" 1 "view" old
have "from o/other@1.0.0" new false; try "another repository's version is refused, also with the same bytes" 1 "view" new
try "a server error is tried again" 0 "view create sleep 10 view create" new "create before"
try "an error after the write has landed writes nothing twice" 0 "view create sleep 10 view" new "create after"
have "from o/me@1.0.0" old false; try "a failed replacement is tried again" 0 "view upload sleep 10 view upload" new "upload before"
have "from o/other@1.0.0" old false; try "a failed lookup never overwrites another repository's version" 1 "view create sleep 10 view" old "view before"
try "it gives up after five attempts" 1 "view create sleep 10 view create sleep 30 view create sleep 60 view create sleep 120 view create" - "create before" "create before" "create before" "create before" "create before"
echo
[ "$bad" -eq 0 ] && echo "all cases hold" || { echo "$bad case(s) failed"; exit 1; }
