#!/usr/bin/env python3
"""The krateo.io/requires-* check (PUBLISHING.md rule 21): every fixture gets the answer it should, and every rule
is proven by disabling it.

  good/        every form in use today and the new ones: exit 0, nothing refused, nothing warned, and the output says
               what it read ("no findings" and "never ran" differ).
  bad/         one thing wrong each: exit 1, with the rule's own message.
  near-miss/   a key that is a variant of a reserved word: exit 0 with one warning naming the key it likely meant, and
               exit 1 when warnings are made to fail.
  tree cases   discovery (vendored subcharts and example/test directories are not charts), an unreadable Chart.yaml,
               and a directory with no chart at all.

Then each mutant is a copy of check.py with one rule disabled; the fixtures that depend on the rule must now be
answered differently (a bad fixture accepted, a near miss unwarned, a good one still fine). A mutant whose text is not
in check.py exactly once is VOID, never a pass. Needs python3 and PyYAML.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CHECK = os.path.join(ROOT, ".github", "actions", "requires-check", "check.py")
failures = []


def run(script, path, warnings_fail=False):
    env = dict(os.environ)
    env.pop("REQUIRES_WARNINGS_FAIL", None)
    if warnings_fail:
        env["REQUIRES_WARNINGS_FAIL"] = "1"
    p = subprocess.run([sys.executable, "-I", script, path], capture_output=True, text=True, env=env)
    return p.returncode, p.stdout + p.stderr


def expect(label, ok, detail=""):
    if not ok:
        failures.append(label + (": " + detail if detail else ""))
        print("FAIL " + label + (": " + detail if detail else ""))
    else:
        print("ok   " + label)


def cases(kind):
    d = os.path.join(HERE, kind)
    return sorted(os.listdir(d))


# What each bad fixture is refused for: a phrase of the message, and nothing else is accepted as the reason.
BAD = {
    "crd-group-kind": "is not <plural>.<group>",
    "crd-no-group": "is not <plural>.<group>",
    "crd-uppercase": "is not <plural>.<group>",
    "crd-trailing-comma": "empty element",
    "crd-empty": "empty element",
    "crd-list": "must be a string",
    "namespace-uppercase": "is not a lowercase DNS label",
    "namespace-dot": "is not a lowercase DNS label",
    "namespace-too-long": "is not a lowercase DNS label",
    "namespace-second-bad": "element 'Bad_One' is not a lowercase DNS label",
    "provider-no-group": "is not <plural>.<group>",
    "provider-kind-form": "is not <plural>.<group>",
    "target": "requires-target is refused",
    "target-empty": "requires-target is refused",
    "chart-no-numeric": "no numeric version component",
    "chart-pods-v1": "no numeric version component",
    "chart-int": "must be a string",
    "chart-list": "must be a string",
    "chart-near-miss-with-list": "no numeric version component",
    "crd-pack-no-numeric": "no numeric version component",
}
NEAR = {
    "upper-case": "krateo.io/requires-crd",
    "underscore": "krateo.io/requires-crd",
    "plural-crds": "krateo.io/requires-crd",
    "plural-namespaces": "krateo.io/requires-namespace",
    "plural-providers": "krateo.io/requires-provider",
    "plural-targets": "krateo.io/requires-target",
    "upper-namespace": "krateo.io/requires-namespace",
    "reason-plural": "krateo.io/requires-crd-reason",
    "plural-crd-suffix": "krateo.io/requires-example-pack-crd",
    "plural-crd-suffix-reason": "krateo.io/requires-example-pack-crd-reason",
}
# A CRD pack's range the portal would not read: exit 0, one warning with this phrase, exit 1 when warnings fail.
RANGE = {"caret": "range not understood: '^1.2'", "space-separated": "range not understood: '>=1.2.3 <2.0.0'",
         "bare-version": "range not understood: '1.2.0'"}


def check_good(script, tag):
    for c in cases("good"):
        code, out = run(script, os.path.join(HERE, "good", c))
        expect("%s good/%s accepted" % (tag, c), code == 0 and "::error" not in out and "::warning" not in out,
               out.strip()[:300])
        expect("%s good/%s says what it read" % (tag, c), "read " in out and "1 chart(s), 0 refused, 0 warned" in out)


def check_bad(script, tag, only=None):
    res = {}
    for c in cases("bad"):
        if only and c not in only:
            continue
        code, out = run(script, os.path.join(HERE, "bad", c))
        res[c] = (code, out)
        if tag == "":
            expect("bad/%s refused with its own message" % c, code == 1 and BAD[c] in out and out.count("::error") >= 1,
                   out.strip()[:300])
    return res


def check_near(script, tag, only=None):
    res = {}
    for c in cases("near-miss"):
        if only and c not in only:
            continue
        code, out = run(script, os.path.join(HERE, "near-miss", c))
        res[c] = (code, out)
        if tag == "":
            want = "Did you mean '%s'" % NEAR[c]
            expect("near-miss/%s warns naming the likely key" % c,
                   code == 0 and want in out and out.count("::warning") == 1 and "::error" not in out,
                   out.strip()[:300])
            code2, _ = run(script, os.path.join(HERE, "near-miss", c), warnings_fail=True)
            expect("near-miss/%s fails when warnings are made to fail" % c, code2 == 1)
    return res


def check_range(script, tag, only=None):
    res = {}
    for c in cases("range-warn"):
        if only and c not in only:
            continue
        code, out = run(script, os.path.join(HERE, "range-warn", c))
        res[c] = (code, out)
        if tag == "":
            expect("range-warn/%s warns that the range is not understood" % c,
                   code == 0 and RANGE[c] in out and out.count("::warning") == 1 and "::error" not in out, out.strip()[:300])
            code2, _ = run(script, os.path.join(HERE, "range-warn", c), warnings_fail=True)
            expect("range-warn/%s fails when warnings are made to fail" % c, code2 == 1)
    return res


def tree_cases():
    good = open(os.path.join(HERE, "good", "absent", "Chart.yaml")).read()
    bad = open(os.path.join(HERE, "bad", "target", "Chart.yaml")).read()
    t = tempfile.mkdtemp()
    try:
        def put(rel, text):
            p = os.path.join(t, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(text)
        put("chart/Chart.yaml", good)
        # None of these is a first-class chart: a vendored subchart, and example and test directories.
        put("chart/charts/dep/Chart.yaml", bad)
        put("examples/x/Chart.yaml", bad)
        put("chart/test/y/Chart.yaml", bad)
        return t, put
    except Exception:
        shutil.rmtree(t)
        raise


def main():
    print("== fixtures")
    check_good(CHECK, "")
    check_bad(CHECK, "")
    check_near(CHECK, "")
    check_range(CHECK, "")

    print("== discovery and failure modes")
    t, put = tree_cases()
    try:
        code, out = run(CHECK, t)
        expect("a vendored subchart and example/test directories are not charts", code == 0 and "1 chart(s)" in out, out[:300])
        put("second/Chart.yaml", open(os.path.join(HERE, "bad", "target", "Chart.yaml")).read())
        code, out = run(CHECK, t)
        expect("a bad chart beside a good one is refused and the good one is still listed",
               code == 1 and "2 chart(s), 1 refused" in out, out[:300])
    finally:
        shutil.rmtree(t)
    t = tempfile.mkdtemp()
    try:
        code, out = run(CHECK, t)
        expect("a directory with no chart fails: it checked nothing", code == 1 and "checked nothing" in out, out[:300])
        open(os.path.join(t, "Chart.yaml"), "w").write("name: [unclosed\n")
        code, out = run(CHECK, t)
        expect("an unreadable Chart.yaml fails, it is not skipped", code == 1 and "cannot be read" in out, out[:300])
    finally:
        shutil.rmtree(t)

    print("== mutants: each rule disabled must change the answer")
    src = open(CHECK).read()
    # name, old text (exactly once), new text, bad fixtures that must now pass, near-miss fixtures that must now
    # not warn, whether the no-chart / vendored / unreadable arms are the ones to watch ("tree").
    mutants = [
        ("crd element form", 'ok, want = PLURAL_GROUP, "<plural>.<group>, as `kubectl get crd` writes it"',
         'ok, want = re.compile(".*"), "x"', ["crd-group-kind", "crd-no-group", "crd-uppercase", "provider-no-group",
                                               "provider-kind-form"], []),
        ("namespace label form", "ok, want = NAMESPACE,", "ok, want = re.compile('.*'),",
         ["namespace-uppercase", "namespace-dot", "namespace-too-long", "namespace-second-bad"], []),
        ("empty element", 'out.append("has an empty element (a stray or trailing comma)")', "pass",
         ["crd-trailing-comma", "crd-empty"], []),
        ("target refused", 'if rest == "target":', 'if rest == "target":\n            continue\n        if False:', ["target", "target-empty"], []),
        ("numeric component", "elif not NUMERIC_COMPONENT.search(value):", "elif False:",
         ["chart-no-numeric", "chart-pods-v1", "chart-near-miss-with-list"], []),
        ("string only", "if not isinstance(value, str):",
         "value = value if isinstance(value, str) else str(value)\n        if False:", ["crd-list", "chart-int", "chart-list"], []),
        ("near-miss warning", "        if hint:\n", "        if False:\n", [], list(NEAR)),
        ("near-miss plural", "if word in (r, r + \"s\"):", "if word == r:",
         [], ["plural-crds", "plural-namespaces", "plural-providers", "plural-targets"]),
        ("near-miss case", 'norm = key.lower().replace("_", "-")', 'norm = key.replace("_", "-")', [],
         ["upper-case", "upper-namespace"]),
        ("near-miss crd suffix", '    m = re.match(r"^requires-(.+)-crds(-reason)?$", norm)\n    if m:',
         '    m = re.match(r"^requires-(.+)-crds(-reason)?$", norm)\n    if False:', [],
         ["plural-crd-suffix", "plural-crd-suffix-reason"]),
        ("near-miss separator", 'norm = key.lower().replace("_", "-")', "norm = key.lower()", [], ["underscore"]),
    ]
    tmp = tempfile.mkdtemp()
    try:
        m = os.path.join(tmp, "check.py")
        old = "elif not RANGE.match(value):"
        assert src.count(old) == 1, "VOID: the range mutant's text is not in check.py exactly once"
        open(m, "w").write(src.replace(old, "elif False:"))
        for c, (code, out) in check_range(m, "m").items():
            expect("mutant 'crd range grammar': range-warn/%s no longer warns" % c, "::warning" not in out, out.strip()[:200])
        for name, old, new, bad_now_ok, near_now_silent in mutants:
            if src.count(old) != 1:
                print("VOID: mutant '%s': its text is not in check.py exactly once" % name)
                sys.exit(2)
            m = os.path.join(tmp, "check.py")
            open(m, "w").write(src.replace(old, new))
            res = check_bad(m, "m", only=bad_now_ok) if bad_now_ok else {}
            for c in bad_now_ok:
                code, out = res[c]
                expect("mutant '%s': bad/%s is no longer refused for its own reason" % (name, c),
                       "Traceback" not in out and (code == 0 or BAD[c] not in out), out.strip()[:200])
            res = check_near(m, "m", only=near_now_silent) if near_now_silent else {}
            for c in near_now_silent:
                code, out = res[c]
                expect("mutant '%s': near-miss/%s no longer warns" % (name, c),
                       "::warning" not in out or NEAR[c] not in out, out.strip()[:200])
        # The tree arms.
        for name, old, new, want in [
            ("vendored subchart skipped", 'os.path.basename(parent) == "charts"', 'os.path.basename(parent) == "never"', "vendored"),
            ("example directories pruned", '"examples", ', '', "pruned"),
            ("nothing checked fails", "if n_chart == 0:", "if False:", "empty"),
            ("unreadable fails", "except Exception as e:  # unreadable is a failure, never a pass", "except ZeroDivisionError as e:", "unreadable"),
        ]:
            if src.count(old) != 1:
                print("VOID: mutant '%s': its text is not in check.py exactly once" % name)
                sys.exit(2)
            m = os.path.join(tmp, "check.py")
            open(m, "w").write(src.replace(old, new))
            if want in ("vendored", "pruned"):
                t, put = tree_cases()
                try:
                    code, out = run(m, t)
                    expect("mutant '%s': the extra chart is now found and refused" % name, code == 1, out[:200])
                finally:
                    shutil.rmtree(t)
            elif want == "empty":
                t = tempfile.mkdtemp()
                try:
                    code, out = run(m, t)
                    expect("mutant '%s': an empty directory now passes" % name, code == 0, out[:200])
                finally:
                    shutil.rmtree(t)
            else:
                t = tempfile.mkdtemp()
                try:
                    open(os.path.join(t, "Chart.yaml"), "w").write("name: [unclosed\n")
                    try:
                        code, out = run(m, t)
                    except Exception:
                        code = 0
                    expect("mutant '%s': an unreadable Chart.yaml is no longer a plain failure" % name,
                           code != 1 or "cannot be read" not in out, out[:200])
                finally:
                    shutil.rmtree(t)
    finally:
        shutil.rmtree(tmp)

    print()
    if failures:
        print("%d FAILURE(S)" % len(failures))
        sys.exit(1)
    print("all cases and mutants behave")


main()
