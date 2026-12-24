#!/usr/bin/env python3
r"""Run release-preflight.yaml's hook step against every fixture and check its exit code.

The step's shell is read out of the workflow file itself, so this tests the bytes callers run, not a
copy that could drift from them. A failing case cannot be shown as a failing job without turning this
repository's own CI red, so the refusal semantics are tested here, on the step, and the wiring (a call
through `uses:`, and `needs:` gating the job after it) by the passing calls in
test-release-preflight.yaml.

Rule 13 before any push: the version is checked against the plain X.Y.Z pattern before the hook runs.
The RULE13 cases run on the `absent` fixture, so only that check can refuse them. Then two mutants, each
of which every refused RULE13 case must notice:
  - the check deleted;
  - the pattern loosened to `^[0-9]+\.[0-9]+\.[0-9]+$`, github-provider-kog#111's own check, which
    accepted 0.015.0.
Last, the pattern must be byte-identical to the one publish-chart.yaml refuses at index time, so the
two cannot drift.

Run from the repository root: python3 test/release-preflight/run-cases.py
"""
import re
import os
import subprocess
import sys
import tempfile

import yaml

WORKFLOW = ".github/workflows/release-preflight.yaml"
STEP = "Run hack/release-preflight"
FIX = "test/release-preflight"

# (fixture dir, version, expect success?, text the output must contain)
CASES = [
    ("absent", "9.8.7", True, "declares no release preflight"),
    ("passes", "9.8.8", True, "fixture: preflight ok for 9.8.8"),
    ("passes", "1.2.3", False, "expected version 9.8.8"),       # the version really arrives as $1
    ("passes", "", False, "empty version"),
    ("fails", "9.8.7", False, "fixture: refusing release 9.8.7"),
    ("not-executable", "9.8.7", False, "is not executable"),
    ("dangling", "9.8.7", False, "is not a regular file"),
]

# Rule 13, on the fixture without a hook: only the version check decides. (version, plain?)
RULE13 = [
    ("1.2.3", True), ("0.0.0", True), ("10.20.30", True), ("0.15.0", True),
    ("0.015.0", False),          # leading zero: github-provider-kog#111's check accepted it
    ("01.2.3", False), ("1.02.3", False),
    ("v1.2.3", False), ("1.2.3-rc.1", False), ("1.2.3-main.gabc1234", False), ("1.2.3+build.5", False),
    ("1.2", False), ("1.2.3.4", False), (" 1.2.3", False), ("1.2.3 ", False), ("x.y.z", False),
]
# allow-prerelease: true (a release that is never indexed), on the same fixture. (version, accepted?)
RULE13_PRE = [
    ("1.2.3", True), ("1.2.3-rc.1", True), ("0.3.74-main.g5bc3e76", True), ("2.13.127-rehearsal.1", True),
    ("1.0.0-alpha", True), ("1.2.3-0", True), ("1.2.3-x-y", True), ("1.2.3--", True),
    ("1.2.3-01", False), ("1.2.3-rc.01", False),            # numeric identifier with a leading zero (SemVer 2.0 s.9)
    ("1.2.3+build.5", False), ("1.2.3-rc.1+b", False),     # still no +build
    ("1.2.3-", False), ("1.2.3-rc..1", False), ("0.015.0-rc.1", False), ("v1.2.3-rc.1", False), ("1.2", False),
]
LOOSE = "PLAIN_VERSION='^[0-9]+\\.[0-9]+\\.[0-9]+$'"
PATTERN = re.compile(r"^\s*PLAIN_VERSION='([^']*)'\s*$", re.M)


def step_script():
    wf = yaml.safe_load(open(WORKFLOW))
    steps = wf["jobs"]["preflight"]["steps"]
    matches = [s for s in steps if s.get("name") == STEP]
    if len(matches) != 1:
        sys.exit("FAIL: expected exactly one step named %r in %s, found %d" % (STEP, WORKFLOW, len(matches)))
    return matches[0]["run"]


def named_step(name):
    wf = yaml.safe_load(open(WORKFLOW))
    steps = wf["jobs"]["preflight"]["steps"]
    matches = [s for s in steps if s.get("name") == name]
    if len(matches) != 1:
        sys.exit("FAIL: expected exactly one step named %r in %s, found %d" % (name, WORKFLOW, len(matches)))
    return matches[0], [s.get("name") for s in steps]


# The requires-check (rule 21): found is decided from the tree. (fixture, found?)
CHARTS = [("passes", "true"), ("subdir", "true"), ("nochart", "false"), ("absent", "false"), ("onlypruned", "false")]


def requires_check_cases():
    """Returns the number of failures. The discovery step is run as written; the wiring is read from the file."""
    failures = 0
    find, order = named_step("Look for a chart")
    chk, _ = named_step("Check krateo.io/requires-*")

    def discover(script, fixture):
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
            f.write(script)
        out = tempfile.NamedTemporaryFile("w", suffix=".out", delete=False)
        out.close()
        env = dict(os.environ, WORKDIR=os.path.join(FIX, fixture), GITHUB_OUTPUT=out.name)
        p = subprocess.run(["bash", f.name], env=env, capture_output=True, text=True)
        got = open(out.name).read().strip()
        os.unlink(f.name)
        os.unlink(out.name)
        return p.returncode, got, p.stdout + p.stderr

    for fixture, want in CHARTS:
        rc, got, text = discover(find["run"], fixture)
        notice_ok = (want == "true") or ("::notice::" in text)
        good = rc == 0 and got == "found=" + want and notice_ok
        failures += not good
        print("%s  charts    %-11s exit=%d %s (want found=%s%s)" % ("ok  " if good else "FAIL", fixture, rc, got, want,
                                                                    "" if want == "true" else " and a notice"))
    # Mutant: a discovery that always says yes. The fixtures without a chart must notice.
    always = find["run"].replace('found=false\n', 'found=true\n', 1).replace('if [ "${found}" != "true" ]', 'if false', 1)
    if always == find["run"]:
        failures += 1
        print("FAIL  the discovery step does not start from found=false; its mutant cannot be made")
    else:
        caught = [f for f, w in CHARTS if w == "false" and discover(always, f)[1] != "found=false"]
        failures += not caught
        print("%s  mutant    %-11s %s" % ("ok  " if caught else "FAIL", "found always",
                                         "caught by %s" % ", ".join(caught) if caught else "NOT CAUGHT"))
    # Wiring: the check runs only when a chart was found, is pinned by a 40-hex commit, cannot be skipped by a
    # failure, and runs before the repository's hook.
    uses = chk.get("uses", "")
    wiring = [
        ("condition is exactly found == 'true'", str(chk.get("if", "")).replace(" ", "") == "${{steps.charts.outputs.found=='true'}}"),
        ("pinned by a 40-hex commit", re.search(r"/requires-check@[0-9a-f]{40}(\s|$)", uses) is not None),
        ("no continue-on-error", "continue-on-error" not in chk and "continue-on-error" not in find),
        ("path is the working-directory input", chk.get("with", {}).get("path") == "${{ inputs.working-directory }}"),
        ("runs after the discovery and before the hook", order.index("Look for a chart") < order.index("Check krateo.io/requires-*") < order.index(STEP)),
        ("no input switches it off", not any("require" in k for k in yaml.safe_load(open(WORKFLOW))[True]["workflow_call"]["inputs"])),
    ]
    for label, good in wiring:
        failures += not good
        print("%s  wiring    %s" % ("ok  " if good else "FAIL", label))
    return failures


def main():
    script = step_script()
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
        f.write(script)
        path = f.name
    failures = 0
    # The dangling-link fixture is built here, not committed: this repository hosts actions (index-gate),
    # and a caller's runner unpacks the whole repository archive at the pinned commit to run one. A
    # committed dangling symlink failed that unpacking ("Could not find file ...") for every caller of
    # release-oci 2.0.0, before any step ran. test-repository-archive.yaml refuses any tracked symlink.
    dangling = tempfile.mkdtemp()
    os.makedirs(os.path.join(dangling, "hack"))
    os.symlink("does-not-exist", os.path.join(dangling, "hack", "release-preflight"))
    for fixture, version, want_ok, want_text in CASES:
        workdir = dangling if fixture == "dangling" else os.path.join(FIX, fixture)
        env = dict(os.environ, VERSION=version, WORKDIR=workdir)
        p = subprocess.run(["bash", path], env=env, capture_output=True, text=True)
        out = p.stdout + p.stderr
        ok = (p.returncode == 0) == want_ok and want_text in out
        failures += not ok
        print("%s  %-15s version=%-6r exit=%d  (want %s, %r)"
              % ("ok  " if ok else "FAIL", fixture, version, p.returncode,
                 "success" if want_ok else "failure", want_text))
        if not ok:
            print("      output: " + out.strip().replace("\n", "\n              "))
    def run13(script_text, version, allow="false"):
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as g:
            g.write(script_text)
        env = dict(os.environ, VERSION=version, WORKDIR=os.path.join(FIX, "absent"), ALLOW_PRERELEASE=allow)
        p = subprocess.run(["bash", g.name], env=env, capture_output=True, text=True)
        os.unlink(g.name)
        return p.returncode == 0, p.stdout + p.stderr

    for version, plain in RULE13:
        ok, out = run13(script, version)
        good = ok == plain and (plain or "is not a plain X.Y.Z" in out)
        failures += not good
        print("%s  rule 13   version=%-22r exit=%d  (want %s)" % ("ok  " if good else "FAIL", version, 0 if ok else 1,
                                                                  "success" if plain else "refusal"))
        if not good:
            print("      output: " + out.strip().replace("\n", "\n              "))
    for version, accepted in RULE13_PRE:
        ok, out = run13(script, version, "true")
        good = ok == accepted
        failures += not good
        print("%s  pre-release version=%-24r exit=%d  (want %s)" % ("ok  " if good else "FAIL", version, 0 if ok else 1,
                                                                   "success" if accepted else "refusal"))
        if not good:
            print("      output: " + out.strip().replace("\n", "\n              "))
    # Mutant: the input ignored, a pre-release accepted for an indexed release too. RULE13's -rc cases must notice.
    ignored = script.replace('[ "${ALLOW_PRERELEASE:-false}" = "true" ]', "true", 1)
    if ignored == script:
        failures += 1
        print("FAIL  the allow-prerelease test is not in the step; its mutant cannot be made")
    else:
        caught = [v for v, plain in RULE13 if not plain and "-" in v.lstrip("v") and run13(ignored, v)[0] is True]
        failures += not caught
        print("%s  mutant %-44s %s" % ("ok  " if caught else "FAIL", "allow-prerelease ignored (always on)",
                                      "caught by %s" % ", ".join(caught) if caught else "NOT CAUGHT by any case"))
    lines = script.split("\n")
    b = [i for i, l in enumerate(lines) if "# BEGIN rule-13 preflight check" in l]
    e = [i for i, l in enumerate(lines) if "# END rule-13 preflight check" in l]
    m = PATTERN.findall(script)
    if len(b) != 1 or len(e) != 1 or len(m) != 1:
        failures += 1
        print("FAIL  the rule-13 block or its PLAIN_VERSION is not marked exactly once; the mutants cannot be made")
    else:
        mutants = [("check deleted", "\n".join(lines[:b[0]] + lines[e[0] + 1:])),
                   ("pattern loosened (github-provider-kog#111)", PATTERN.sub(lambda _m: "          " + LOOSE, script, count=1))]
        for label, mutant in mutants:
            caught = [v for v, plain in RULE13 if not plain and run13(mutant, v)[0] is True]
            good = bool(caught)
            failures += not good
            print("%s  mutant %-44s %s" % ("ok  " if good else "FAIL", label,
                                          "caught by %s" % ", ".join(caught) if good else "NOT CAUGHT by any case"))
        # One definition: the pattern publish-chart.yaml refuses at index time is this one, byte for byte.
        pub = PATTERN.findall(open(".github/actions/index-gate/gate.sh").read())
        same = len(pub) == 1 and pub[0] == m[0]
        failures += not same
        print("%s  pattern identical to the index gate's, gate.sh (%s)" % ("ok  " if same else "FAIL", pub if not same else m[0]))
    failures += requires_check_cases()
    os.unlink(path)
    print("%d case(s), %d rule-13 case(s), %d pre-release case(s), %d failure(s)" % (len(CASES), len(RULE13), len(RULE13_PRE), failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
