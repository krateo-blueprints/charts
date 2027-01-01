#!/usr/bin/env bash
# Self-test for the blob-store step's writes (publish-chart.yaml, "[store]"). Local: no network. It reads store_once()
# and store_chart() out of the workflow, so it tests the bytes callers run, against a stub `gh` that keeps releases in a
# folder and can fail as GitHub does (HTTP 500 before the write, or after the write has landed), a stub `curl` that
# serves that folder or answers 503 or not at all, and a `sleep` that only counts. Packages are real archives.
set -u
WF="${1:-$(dirname "$0")/../../.github/workflows/publish-chart.yaml}"
block="$(sed -n '/# \[store\]/,/# \[\/store\]/p' "$WF" | sed 's/^          //')"
[ -n "$block" ] || { echo "FAIL: [store] block not found in $WF"; exit 1; }
eval "$block"

W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
STORE=o/store SRC=o/me TAG=1.0.0 RELEASES_BASE=https://store me=o/me stored="$W/stored"
canon() { tr '[:upper:]' '[:lower:]' <<< "$1"; }
sleep() { echo "sleep $1" >> "$W/calls"; }
curl() { # -o FILE ... URL; prints the status code, as -w does
  local out="" url="" f; while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift ;; https://*) url="$1" ;; esac; shift; done
  local b; b="$(basename "$url" .tgz)"
  f="$(fault curl)"; [ "$f" = dead ] && { printf 000; return 28; }; [ "$f" = busy ] && { echo sorry > "$out"; printf 503; return 0; }
  if [ -f "$W/rel/$b/asset" ] && [ "$(cat "$W/rel/$b/draft")" = false ]; then cp "$W/rel/$b/asset" "$out"; printf 200; else echo none > "$out"; printf 404; fi
}
LOCK="" REV="" NOTE="" # what the next packages carry: the lock's time, the commit, another annotation
pack() { # <content> <file> [time]: one chart as helm packs it, with the time inside
  local d; d="$(mktemp -d)"; mkdir "$d/foo"; echo "$1" > "$d/foo/values.yaml"
  { echo "name: foo"; echo "version: 1.0.0"; [ -z "$REV$NOTE" ] || echo "annotations:"; [ -z "$NOTE" ] || echo "  krateo.io/kind: $NOTE"; [ -z "$REV" ] || echo "  org.opencontainers.image.revision: $REV"; } > "$d/foo/Chart.yaml"
  [ -z "$LOCK" ] || printf 'dependencies: []\ngenerated: "%s"\n' "$LOCK" > "$d/foo/Chart.lock"
  tar --mtime="@${3:-1}" --sort=name -C "$d" -czf "$2" foo; rm -rf "$d"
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
# have <notes> <asset content or -> <draft> [time]: a release that is already in the store
have() { mkdir -p "$W/rel/foo-1.0.0"; echo "$1" > "$W/rel/foo-1.0.0/notes"; [ "$2" = - ] || pack "$2" "$W/rel/foo-1.0.0/asset" "${4:-1}"; echo "$3" > "$W/rel/foo-1.0.0/draft"; }
# try <label> <exit> <expected calls> <expected stored content or -> [faults...]
try() {
  local label="$1" want="$2" calls="$3" content="$4" rc got now; shift 4
  : > "$W/calls"; printf '%s\n' "$@" > "$W/faults"; pack new "$W/foo-1.0.0.tgz"
  store_chart foo-1.0.0 "$W/foo-1.0.0.tgz" > "$W/out" 2>&1; rc=$?
  got="$(tr '\n' ' ' < "$W/calls" | sed 's/ $//')"; now="$(tar -xzOf "$W/rel/foo-1.0.0/asset" foo/values.yaml 2>/dev/null || echo -)"
  if [ "$rc" = "$want" ] && [ "$got" = "$calls" ] && [ "$now" = "$content" ] && { [ "$rc" != 0 ] || { [ "$(cat "$W/rel/foo-1.0.0/draft")" = false ] && cmp -s "$W/foo-1.0.0.tgz" "$W/rel/foo-1.0.0/asset"; }; }; then echo "ok   $label"
  else echo "FAIL $label: exit $rc, calls: $got, stored: $now"; cat "$W/out"; bad=$((bad+1)); fi
  rm -rf "$W/rel"
}
try "a new version is created" 0 "view create" new
have "from o/me@1.0.0" new false; try "the same bytes are not written again" 0 "view" new
have "from o/me@1.0.0" old false; try "other contents of the same owner are refused, once" 1 "view" old
have "from o/me@1.0.0" new false 2; try "the same files packed at another time: the stored package counts" 0 "view" new
LOCK=2026-12-30; have "from o/me@1.0.0" new false; LOCK=2027-01-01; try "only the time in Chart.lock differs: the stored package counts" 0 "view" new; LOCK=""
REV=aaa; have "from o/me@1.0.0" new false; REV=bbb; try "only the commit it was built from differs: the stored package counts" 0 "view" new
REV=aaa; have "from o/me@1.0.0" new false; REV=""; try "only one names its commit: the stored package counts" 0 "view" new
NOTE=operator; have "from o/me@1.0.0" new false; NOTE=outcome; try "another annotation differs: refused" 1 "view" new; NOTE=""
have "from o/me@1.0.0" new false; echo broken > "$W/rel/foo-1.0.0/asset"; try "a stored package that can't be read is refused" 1 "view" -
grep -q "can't be read. Delete the file foo-1.0.0.tgz" "$W/out" && echo "ok   and the message says what to do" || { echo "FAIL the message about the unreadable package"; cat "$W/out"; bad=$((bad+1)); }
have "from o/me@1.0.0" new false; try "an unclear answer about the stored package writes nothing" 0 "view sleep 10 view sleep 30 view" new "curl busy" "curl dead"
have "from o/me@1.0.0" old false; try "after an unclear answer, other contents are refused too" 1 "view sleep 10 view" old "curl busy"
have "from o/me@1.0.0" - false; try "a release without its package gets it" 0 "view upload" new
have "from o/me@1.0.0" new true; try "a draft that was left over is published" 0 "view upload edit" new
have "from o/other@1.0.0" old false; try "another repository's version is refused, once" 1 "view" old
have "from o/other@1.0.0" new false; try "another repository's version is refused, also with the same bytes" 1 "view" new
try "a server error is tried again" 0 "view create sleep 10 view create" new "create before"
try "an error after the write has landed writes nothing twice" 0 "view create sleep 10 view" new "create after"
have "from o/me@1.0.0" - false; try "a failed upload is tried again" 0 "view upload sleep 10 view upload" new "upload before"
have "from o/other@1.0.0" old false; try "a failed lookup never overwrites another repository's version" 1 "view create sleep 10 view" old "view before"
try "it gives up after five attempts" 1 "view create sleep 10 view create sleep 30 view create sleep 60 view create sleep 120 view create" - "create before" "create before" "create before" "create before" "create before"
# files <label> <wanted exit> <wanted word in the output> <command that changes the new chart, run inside it>
files() {
  local d rc out; d="$(mktemp -d)"; mkdir -p "$d/a/foo/templates" "$d/b"; printf 'name: foo\nversion: 1.0.0\n' > "$d/a/foo/Chart.yaml"; echo x > "$d/a/foo/templates/x y.yaml"; ln -s Chart.yaml "$d/a/foo/link"
  cp -R "$d/a/foo" "$d/b/"; (cd "$d/b/foo" && eval "$4"); tar -C "$d/a" -czf "$d/a.tgz" foo; tar -C "$d/b" -czf "$d/b.tgz" foo; [ -z "${5:-}" ] || echo broken > "$d/b.tgz"
  out="$(same_files "$d/a.tgz" "$d/b.tgz" 2>&1)"; rc=$?
  if [ "$rc" = "$2" ] && grep -q "$3" <<< "$out"; then echo "ok   files: $1"; else echo "FAIL files: $1: exit $rc: $out"; bad=$((bad+1)); fi; rm -rf "$d"
}
files "nothing changed" 0 "" true
files "only rights changed" 0 "" 'chmod 755 Chart.yaml'
files "a file more" 1 more.yaml 'echo > templates/more.yaml'
files "a file less" 1 "x y.yaml" 'rm "templates/x y.yaml"'
files "a file renamed" 1 z.yaml 'mv "templates/x y.yaml" templates/z.yaml'
files "a changed file" 1 "x y.yaml" 'echo y > "templates/x y.yaml"'
files "a link that points elsewhere" 1 link 'ln -sf /etc/passwd link'
files "a link that became a file" 1 link 'rm link; cp Chart.yaml link'
files "generated: outside the lock files counts" 1 Chart.yaml 'echo "generated: x" >> Chart.yaml'
files "an archive that can't be read" 2 "" true broken
echo
[ "$bad" -eq 0 ] && echo "all cases hold" || { echo "$bad case(s) failed"; exit 1; }
