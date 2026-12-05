#!/usr/bin/env bash
# Self-test for the blob-store step's name check (publish-chart.yaml, "[name-check]").
# Pure bash: no network, no gh, no tar, no yq. It reads check_base() out of the workflow, so it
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
echo
[ "$bad" -eq 0 ] && echo "all cases hold" || { echo "$bad case(s) failed"; exit 1; }
