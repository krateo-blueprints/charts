#!/usr/bin/env bash
# Self-test for the blob-store step's name check (publish-chart.yaml, "[name-check]").
# Pure bash and local: no network, no gh (needs tar and mikefarah yq, as the step does). It reads check_base() out of the workflow, so it
# tests the bytes callers run, then calls it with the name and version a Chart.yaml would carry.
set -u
WF="$(dirname "$0")/../../.github/workflows/publish-chart.yaml"
block="$(sed -n '/# \[name-check\]/,/# \[\/name-check\]/p' "$WF" | sed 's/^          //')"
[ -n "$block" ] || { echo "FAIL: [name-check] block not found in $WF"; exit 1; }
eval "$block"

bad=0
# expect <accept|refuse> <label> <file base> <Chart.yaml name> <Chart.yaml version>
expect() {
  local want="$1" label="$2" out rc
  out="$(check_base "$3" "$4" "$5" "dist/$3.tgz" 2>&1)"; rc=$?
  if { [ "$want" = accept ] && [ $rc -eq 0 ]; } || { [ "$want" = refuse ] && [ $rc -ne 0 ] && [[ "$out" == ::error::dist/* ]]; }; then
    echo "ok   $want  $label"
  else
    echo "FAIL $want  $label (rc=$rc) $out"; bad=$((bad+1))
  fi
}
expect accept "valid foo-1.2.3"                         foo-1.2.3            foo        1.2.3
expect accept "pre-release + build (spec-derived, no real instance) foo-1.2.3-rc.1+b5" foo-1.2.3-rc.1+b5    foo        1.2.3-rc.1+b5
expect accept "real GHCR chart, hyphen inside the pre-release (measured)" openstack-nova-operator-kog-0.1.13-dev.g8278479 openstack-nova-operator-kog 0.1.13-dev.g8278479
expect accept "real GHCR chart, main.g<sha> pre-release (measured)" openstack-cinder-provider-kog-0.1.0-main.gefc5369 openstack-cinder-provider-kog 0.1.0-main.gefc5369
expect refuse "bare 1.14.2 (this repo's own tag)"       1.14.2               ""         1.14.2
expect accept "hyphenated name my-chart-0.1.0"          my-chart-0.1.0       my-chart   0.1.0
expect refuse "bare 1.15.0 (empty chart name)"          1.15.0               ""         1.15.0
expect refuse "-1.2.3 (empty chart name)"               -1.2.3               ""         1.2.3
expect refuse "-1.2.3 even if Chart.yaml name is '-'"   -1.2.3               -          1.2.3
expect refuse "file name differs from Chart.yaml"       foo-1.2.4            foo        1.2.3
expect refuse "file name has other chart's name"        bar-1.2.3            foo        1.2.3
expect refuse "leading-zero version"                    foo-01.2.3           foo        01.2.3
expect refuse "v-prefixed version"                      foo-v1.2.3           foo        v1.2.3
expect refuse "two-part version"                        foo-1.2              foo        1.2
expect refuse "uppercase chart name"                    Foo-1.2.3            Foo        1.2.3
expect refuse "name with a slash"                       a/b-1.2.3            a/b        1.2.3

# Archives built here. read_chart + check_base, as the step runs them, with the exact message asserted.
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
mk() { # mk <archive file name> <top dir or ""> <Chart.yaml content or "-" for none>
  local d; d="$(mktemp -d -p "$W" 2>/dev/null || mktemp -d "$W/x.XXXX")"; mkdir -p "$d/in${2:+/$2}"
  [ "$3" = "-" ] || printf '%b' "$3" > "$d/in${2:+/$2}/Chart.yaml"
  [ -n "$2" ] || [ "$3" != "-" ] || echo x > "$d/in/README"
  (cd "$d/in" && tar -czf "$W/$1" .); echo "$W/$1"
}
step() { # step <label> <archive path> <expected exact output>
  local out rc
  out="$( { read_chart "$2" && check_base "$(basename "$2" .tgz)" "$CHART_NAME" "$CHART_VERSION" "$2"; } 2>&1 )"; rc=$?
  local want="$3"; [ "$want" = ACCEPT ] && want=""
  local rcok=0; if [ "$3" = ACCEPT ]; then [ $rc -eq 0 ] && rcok=1; else [ $rc -ne 0 ] && rcok=1; fi
  if [ "$out" = "$want" ] && [ $rcok = 1 ]; then
    echo "ok   $1"
  else echo "FAIL $1 (rc=$rc) got: $out"; bad=$((bad+1)); fi
}
Y1='apiVersion: v2\nname: foo\nversion: 1.2.3\n'
step "matched archive foo-1.2.3.tgz is accepted" "$(mk foo-1.2.3.tgz foo "$Y1")" ACCEPT
step "pre-release archive is accepted" "$(mk foo-1.2.3-rc.1+b5.tgz foo 'name: foo\nversion: 1.2.3-rc.1+b5\n')" ACCEPT
t="$(mk bar-9.9.9.tgz foo "$Y1")"
step "renamed tarball (valid chart, wrong file name): mismatch" "$t" "::error::$t: file name is not <chart name>-<chart version> (Chart.yaml says foo-1.2.3)"
t="$(mk 1.15.0.tgz foo "$Y1")"
step "bare 1.15.0 file name over a valid chart: mismatch" "$t" "::error::$t: file name is not <chart name>-<chart version> (Chart.yaml says foo-1.2.3)"
t="$(mk foo-1.2.3.tgz foo -)"
step "no Chart.yaml: unreadable" "$t" "::error::$t: unreadable chart: no foo/Chart.yaml"
t="$(mk -1.2.3.tgz foo 'apiVersion: v2\nversion: 1.2.3\n')"
step "empty name: unreadable" "$t" "::error::$t: unreadable chart: Chart.yaml has an empty name or version"
t="$(mk foo-x.tgz foo 'name: foo\n')"
step "empty version: unreadable" "$t" "::error::$t: unreadable chart: Chart.yaml has an empty name or version"
t="$(mk foo-1.2.3.tgz "" -)"
step "only a top-level file, no directory: unreadable" "$t" "::error::$t: unreadable chart: no README/Chart.yaml"
d="$(mktemp -d "$W/two.XXXX")"; mkdir -p "$d/a" "$d/b"; printf '%b' "$Y1" > "$d/a/Chart.yaml"; printf '%b' "$Y1" > "$d/b/Chart.yaml"
(cd "$d" && tar -czf "$W/foo-1.2.3.tgz" a b); t="$W/foo-1.2.3.tgz"
step "two top-level directories: unreadable" "$t" "::error::$t: unreadable chart: expected exactly one top-level directory"
echo garbage > "$W/zzz-1.0.0.tgz"
step "not a tarball: unreadable" "$W/zzz-1.0.0.tgz" "::error::$W/zzz-1.0.0.tgz: unreadable chart: not a readable .tgz"
echo
[ "$bad" -eq 0 ] && echo "all cases hold" || { echo "$bad case(s) failed"; exit 1; }
