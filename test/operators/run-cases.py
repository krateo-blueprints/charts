#!/usr/bin/env python3
"""The operator annotations (PUBLISHING.md rule 25): every fixture chart gets the answer it should, and every rule is
proven by disabling it. The fixtures are real charts, rendered with `helm template --include-crds`, so what is held to the
render is the render and not a copy of it. The fixtures are for anyone building against the rule: right/ must be
accepted, wrong/ must be refused with the message named below.

  right/   exit 0, no ::error::, and exactly the warnings named in WARN.
  control/ a chart of CRDs that knows nothing of rule 25 (no krateo.io annotation): rule 25 says nothing about it. The only
           line is the kind line the checker has always printed for a chart with no kind (PUBLISHING.md rule 17); the
           requires-check passes it with no finding.
  wrong/   exit 1, with the phrase named in WRONG among the ::error:: lines.

Then each mutant is a copy of templates/check_marketplace.py with one rule disabled; the wrong/ fixtures that depend on it
must now be answered differently. A mutant whose text is not in the script exactly once is VOID, never a pass.
Needs python3, PyYAML and helm. Without helm it FAILS: a run that rendered nothing proved nothing.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(ROOT, "templates", "check_marketplace.py")
REQUIRES = os.path.join(ROOT, ".github", "actions", "requires-check", "check.py")
VOCAB = os.path.join(ROOT, "vocabulary", "marketplace.yaml")
failures = []

# Warnings a right/ fixture must produce (a phrase of each), and nothing else. Absent from the table: none.
WARN = {
    "minimal": ["krateo.io/manages is missing", "krateo.io/provides-component is missing"],
    "provides-missing": ["krateo.io/provides-component is missing"],
}
# What each wrong/ fixture is refused for: a phrase of the message.
WRONG = {
    "manages-unknown": "krateo.io/manages has 'ovh'",
    "manages-twice": "krateo.io/manages names an id twice",
    "manages-space": "krateo.io/manages has ' openstack'",
    "provides-wrong-name": "'example-operator-typo' is not the app.kubernetes.io/name of any Deployment in the render",
    "provides-second-wrong": "'not-rendered' is not the app.kubernetes.io/name of any Deployment in the render",
    "provides-malformed": "'bad name!': not a value of app.kubernetes.io/name",
    "provides-no-deployment": "the render has no Deployment",
    "setup-too-long": "krateo.io/setup has 201 characters, at most 200",
    "setup-markdown": "krateo.io/setup holds Markdown",
    "setup-link": "krateo.io/setup holds Markdown",
    "setup-two-lines": "krateo.io/setup has more than one line",
    "definitions-chart-bad": "krateo.io/definitions-chart is 'Not A Name'",
    "kind-unknown": "krateo.io/kind is 'operators'",
    "pack-no-annotation": "CRD widgets.example.invalid has no krateo.io/definitions-version",
    "pack-other-version": "CRD widgets.example.invalid has krateo.io/definitions-version '1.3.0', the chart's appVersion is '1.4.2'",
    "pack-v-prefix": "CRD widgets.example.invalid has krateo.io/definitions-version 'v1.4.2', the chart's appVersion is '1.4.2'",
    "pack-second-crd-other": "CRD gadgets.example.invalid has krateo.io/definitions-version '1.4.1'",
    "pack-appversion-v": "a definitions chart's appVersion is 'v1.4.2'",
    "definitions-no-crd": "the render holds no CustomResourceDefinition",
    "definitions-with-deployment": "the render holds a Deployment",
}


def expect(label, ok, detail=""):
    if not ok:
        failures.append(label)
        print("FAIL " + label + (": " + detail if detail else ""))
    else:
        print("ok   " + label)


def render(chart_dir, out):
    p = subprocess.run(["helm", "template", "fixture", chart_dir, "--include-crds"], capture_output=True, text=True)
    if p.returncode != 0:
        print("FAIL helm template %s: %s" % (chart_dir, p.stderr.strip()[:300]))
        sys.exit(1)
    open(out, "w").write(p.stdout)


def run(script, group, name, tmp):
    d = os.path.join(HERE, group, name)
    r = os.path.join(tmp, "%s-%s.yaml" % (group, name))
    render(d, r)
    p = subprocess.run([sys.executable, "-I", script, os.path.join(d, "Chart.yaml"), VOCAB, r], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def lines(out, kind):
    return [l for l in out.splitlines() if l.startswith("::%s::" % kind)]


def main():
    if shutil.which("helm") is None:
        print("FAIL helm is not installed: nothing was rendered, so nothing was proven")
        sys.exit(1)
    tmp = tempfile.mkdtemp()
    try:
        for g in ("right", "wrong"):
            have = sorted(os.listdir(os.path.join(HERE, g)))
            known = sorted(WARN.keys() | {"full", "pack", "manages-two", "pack-older"}) if g == "right" else sorted(WRONG)
            expect("%s/ holds exactly the fixtures this runner knows" % g, have == known, "%s vs %s" % (have, known))
        print("== right/")
        for c in sorted(os.listdir(os.path.join(HERE, "right"))):
            code, out = run(SCRIPT, "right", c, tmp)
            warns = lines(out, "warning")
            want = WARN.get(c, [])
            expect("right/%s accepted" % c, code == 0 and not lines(out, "error"), out.strip()[:400])
            expect("right/%s warns exactly as named (%d)" % (c, len(want)),
                   len(warns) == len(want) and all(any(w in l for l in warns) for w in want), "\n".join(warns))
        print("== control/")
        code, out = run(SCRIPT, "control", "old-crds-chart", tmp)
        errs = lines(out, "error")
        expect("control/old-crds-chart: rule 25 adds nothing (only the kind line that is there without it)",
               code == 1 and len(errs) == 1 and "krateo.io/kind is None" in errs[0] and not lines(out, "warning"), out.strip()[-600:])
        rc = subprocess.run([sys.executable, "-I", REQUIRES, os.path.join(HERE, "control", "old-crds-chart")],
                            capture_output=True, text=True)
        expect("control/old-crds-chart: the requires-check finds nothing",
               rc.returncode == 0 and "0 refused, 0 warned" in rc.stdout, (rc.stdout + rc.stderr)[-300:])
        print("== wrong/")
        for c in sorted(WRONG):
            code, out = run(SCRIPT, "wrong", c, tmp)
            expect("wrong/%s refused with its own message" % c, code == 1 and WRONG[c] in out and "Traceback" not in out,
                   out.strip()[-600:])
        print("== mutants: each rule disabled must change the answer")
        src = open(SCRIPT).read()
        mutants = [
            ("manages vocabulary", 'if i not in vocab["runsOn"]:\n                errs.append("krateo.io/manages',
             'if False:\n                errs.append("krateo.io/manages', ["manages-unknown", "manages-space"]),
            ("manages twice", 'if len(set(ids)) != len(ids):\n            errs.append("krateo.io/manages',
             'if False:\n            errs.append("krateo.io/manages', ["manages-twice"]),
            ("component name format", "if not NAME.match(c):", "if False:", ["provides-malformed"]),
            ("component against the render", "if NAME.match(c) and found and c not in found:", "if False:",
             ["provides-wrong-name", "provides-second-wrong"]),
            ("component needs a Deployment", "if not found:", "if False:", ["provides-no-deployment"]),
            ("setup length", "if len(s) > SETUP_MAX:", "if False:", ["setup-too-long"]),
            ("setup one line", 'if "\\n" in s.strip():', "if False:", ["setup-two-lines"]),
            ("setup plain text", "if MARKDOWN.search(s):", "if False:", ["setup-markdown", "setup-link"]),
            ("definitions chart name", "if d is not None and not (", "if False and not (", ["definitions-chart-bad"]),
            ("kind from the vocabulary", "if kind not in vocab[\"kind\"]:", "if False:", ["kind-unknown"]),
            ("definitions CRD without version", "if v is None:", "if False:", ["pack-no-annotation"]),
            ("definitions CRD other version", "elif str(v) != app:", "elif False:",
             ["pack-other-version", "pack-v-prefix", "pack-second-crd-other"]),
            ("definitions appVersion form", "if not VERSION.match(app):", "if False:", ["pack-appversion-v"]),
            ("definitions needs a CRD", "if not crds:", "if False:", ["definitions-no-crd"]),
            ("definitions has no workload", 'for w in sorted({d.get("kind") for d in ds if d.get("kind") in WORKLOADS}):',
             "for w in []:", ["definitions-with-deployment"]),
        ]
        for name, old, new, cases in mutants:
            if src.count(old) != 1:
                print("VOID: mutant '%s': its text is not in check_marketplace.py exactly once" % name)
                sys.exit(2)
            m = os.path.join(tmp, "mutant.py")
            open(m, "w").write(src.replace(old, new))
            for c in cases:
                code, out = run(m, "wrong", c, tmp)
                expect("mutant '%s': wrong/%s is no longer refused for its own reason" % (name, c),
                       "Traceback" not in out and (code == 0 or WRONG[c] not in out), out.strip()[:300])
        # The safety of everybody else's release: if the definitions rules applied to any chart, the control would be hit.
        old = 'if kind == "definitions":'
        assert src.count(old) == 1, "VOID: definitions-scope mutant"
        m = os.path.join(tmp, "mutant.py")
        open(m, "w").write(src.replace(old, "if True:"))
        code, out = run(m, "control", "old-crds-chart", tmp)
        expect("mutant 'definitions rules for every chart': the control is now refused for its CRDs",
               "definitions-version" in out, out.strip()[-300:])
        # The warning for a missing key is a warning: disabling the warning must make it silent, and the fixture still passes.
        old = 'warns.append("krateo.io/manages is missing'
        assert src.count(old) == 1, "VOID: manages warning mutant"
        m = os.path.join(tmp, "mutant.py")
        open(m, "w").write(src.replace(old, 'pass; (lambda *a: None)("krateo.io/manages is missing'))
        code, out = run(m, "right", "minimal", tmp)
        expect("mutant 'manages warning': right/minimal no longer warns about manages",
               code == 0 and "krateo.io/manages is missing" not in out, out.strip()[:300])
    finally:
        shutil.rmtree(tmp)
    print()
    if failures:
        print("%d FAILURE(S)" % len(failures))
        sys.exit(1)
    print("all fixtures and mutants behave")


main()
