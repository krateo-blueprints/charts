#!/usr/bin/env python3
"""The Marketplace annotations of Chart.yaml are values of the closed vocabulary (PUBLISHING.md rules 17, 18, 19, 24, 25, 27).

usage: check_marketplace.py CHART_YAML VOCABULARY_YAML [RENDER_YAML] [--index INDEX_YAML]
       check_marketplace.py --self-test
VOCABULARY_YAML is vocabulary/marketplace.yaml of krateo-blueprints/charts; CI fetches it at a pinned commit, never from a
branch. RENDER_YAML is the chart's `helm template --include-crds` output; with it the operator annotations are held to the
render (rule 25). INDEX_YAML is this repository's index.yaml (or a plain list of chart names); with it every chart named in
krateo.io/definitions-chart must be in it. Exit 0 when the chart is right; exit 1 with one ::error:: line per fault; a warning is a ::warning:: line
and does not change the exit code.
An outcome (krateo.io/kind: outcome) must carry a category, a maturity and a runs-on, each from the vocabulary.
An operator (krateo.io/kind: operator) is held to rule 25: manages (the runsOn ids), provides-component (held to the
render's Deployment labels), definitions-chart (one chart name or a comma-separated list) and setup. A definitions chart
(krateo.io/kind: definitions) must render at least one CustomResourceDefinition and no Deployment, StatefulSet or DaemonSet,
and carry krateo.io/definitions-version equal to its appVersion and krateo.io/definitions-chart equal to its name on every CRD.
krateo.io/install-namespace (one lowercase DNS label) is for these two kinds only. krateo.io/display-name (rule 17) is held to
one line of plain text of at most 60 characters on every chart: an error for an operator or an outcome, a warning for any other. Rule 25 looks at these two kinds only: a chart with another kind, or none, gets nothing from it.
A chart that is given up (rule 27) says so with Helm's own `deprecated: true`; krateo.io/deprecated-reason and
krateo.io/deprecated-successor explain it. A chart that carries none of the three gets nothing from rule 27.
"""
import re
import sys

import yaml

NAME = re.compile(r"^[A-Za-z0-9]([-A-Za-z0-9_.]{0,61}[A-Za-z0-9])?$")  # a Kubernetes label value
CHART_NAME = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
NAMESPACE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")  # one DNS label
DISPLAY_MAX = 60
VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet")
SETUP_MAX = 200
REASON_MAX = 200
# Characters and line starts that Markdown would render: setup is plain text.
MARKDOWN = re.compile(r"[`*\[\]<>]|^\s*(#|>|[-+] |[0-9]+[.)] )|__|\]\(")


def docs(render):
    return [d for d in yaml.safe_load_all(render or "") if isinstance(d, dict)]


def names(value):
    return [n for n in str(value).split(",")]


def check_display_name(a, strict, errs, warns, chart_name=""):
    """Rule 17: the title the Marketplace shows. strict (operator, outcome): faults are errors, a missing one a warning.
    Any other kind: a fault is a warning at most, and a missing one nothing."""
    v = a.get("krateo.io/display-name")
    out = errs if strict else warns
    if v is None:
        if strict:
            warns.append("krateo.io/display-name is missing on chart %r: the portal shows the chart's name as the title" % chart_name)
        return
    if not isinstance(v, str) or not v.strip():
        out.append("krateo.io/display-name is %r: want one line of plain text" % (v,))
        return
    if len(v) > DISPLAY_MAX:
        out.append("krateo.io/display-name has %d characters, at most %d" % (len(v), DISPLAY_MAX))
    if "\n" in v.strip():
        out.append("krateo.io/display-name has more than one line: one line of plain text")
    if MARKDOWN.search(v):
        out.append("krateo.io/display-name holds Markdown (a backtick, *, [, ], <, >, __ or a heading, quote or list "
                   "start): plain text only")


def check_install_namespace(a, kind, errs, warns, chart_name=""):
    """Rule 25: the one namespace a chart of kind operator or definitions belongs in."""
    v = a.get("krateo.io/install-namespace")
    if v is None:
        if kind in ("operator", "definitions"):
            warns.append("krateo.io/install-namespace is missing on chart %r: the person chooses the namespace" % chart_name)
        return
    if kind not in ("operator", "definitions"):
        errs.append("krateo.io/install-namespace is only for krateo.io/kind operator and definitions, this chart's kind is %r"
                    % (kind,))
    if isinstance(v, str) and "," in v:
        errs.append("krateo.io/install-namespace names more than one namespace (%r): exactly one" % v)
    elif not isinstance(v, str) or not NAMESPACE.fullmatch(v):
        errs.append("krateo.io/install-namespace is %r: want exactly one lowercase DNS label (letters, digits and '-', "
                    "at most 63 characters)" % (v,))


def check_deprecated(chart, a, errs, warns, index=None, given_up=()):
    """Rule 27: a chart that is given up. A chart with none of the three fields gets nothing from this rule."""
    flag = (chart or {}).get("deprecated")
    why, successor = a.get("krateo.io/deprecated-reason"), a.get("krateo.io/deprecated-successor")
    if flag is None and why is None and successor is None:
        return
    if flag is not None and not isinstance(flag, bool):
        errs.append("deprecated is %r: want true or false, without quotes" % (flag,))
    elif flag is not True:
        for key, value in (("reason", why), ("successor", successor)):
            if value is not None:
                errs.append("krateo.io/deprecated-%s is set and the chart is not deprecated: the portal shows it only with "
                            "`deprecated: true` in Chart.yaml" % key)
    if why is not None:
        if not isinstance(why, str) or not why.strip():
            errs.append("krateo.io/deprecated-reason is %r: want one line of plain text" % (why,))
        else:
            if len(why) > REASON_MAX:
                errs.append("krateo.io/deprecated-reason has %d characters, at most %d" % (len(why), REASON_MAX))
            if "\n" in why.strip():
                errs.append("krateo.io/deprecated-reason has more than one line: one line of plain text")
            if MARKDOWN.search(why):
                errs.append("krateo.io/deprecated-reason holds Markdown (a backtick, *, [, ], <, >, __ or a heading, quote or "
                            "list start): plain text only")
    if successor is not None:
        if not isinstance(successor, str) or not CHART_NAME.fullmatch(successor):
            errs.append("krateo.io/deprecated-successor is %r: want exactly one chart name (lowercase letters, digits, '-')"
                        % (successor,))
        elif successor == str((chart or {}).get("name") or ""):
            errs.append("krateo.io/deprecated-successor names the chart itself (%r)" % successor)
        elif index is not None and successor not in index:
            errs.append("krateo.io/deprecated-successor names %r, which is not a chart of the index" % successor)
        elif successor in given_up:
            warns.append("krateo.io/deprecated-successor names %r, whose newest version is itself deprecated" % successor)


def given_up_charts(entries):
    """The charts of an index whose newest version is deprecated. Newest is the highest X.Y.Z; pre-releases don't count."""
    out = set()
    for name, versions in (entries or {}).items():
        released = [v for v in versions or [] if VERSION.fullmatch(str(v.get("version") or ""))]
        if released:
            newest = max(released, key=lambda v: tuple(int(x) for x in str(v["version"]).split(".")))
            if newest.get("deprecated") is True:
                out.add(name)
    return out


def check_operator(a, vocab, render, errs, warns, index=None):
    m = a.get("krateo.io/manages")
    if m is None or str(m) == "":
        warns.append("krateo.io/manages is missing: the Marketplace cannot say what this operator manages (allowed ids: %s)"
                     % ", ".join(vocab["runsOn"]))
    else:
        ids = names(m)
        for i in ids:
            if i not in vocab["runsOn"]:
                errs.append("krateo.io/manages has %r, allowed: %s (ids of rule 24, separated by commas, no spaces)"
                            % (i, ", ".join(vocab["runsOn"])))
        if len(set(ids)) != len(ids):
            errs.append("krateo.io/manages names an id twice: %r" % m)
    p = a.get("krateo.io/provides-component")
    if p is None or str(p) == "":
        warns.append("krateo.io/provides-component is missing: no blueprint's requires-<name> can be met by this operator")
    else:
        comps = names(p)
        for c in comps:
            if not NAME.fullmatch(c):
                errs.append("krateo.io/provides-component has %r: not a value of app.kubernetes.io/name "
                            "(names separated by commas, no spaces)" % c)
        if len(set(comps)) != len(comps):
            errs.append("krateo.io/provides-component names a component twice: %r" % p)
        if render is not None:
            found = sorted({((d.get("metadata") or {}).get("labels") or {}).get("app.kubernetes.io/name")
                            for d in docs(render) if d.get("kind") == "Deployment"} - {None})
            if not found:
                errs.append("krateo.io/provides-component is declared and the render has no Deployment with an "
                            "app.kubernetes.io/name label: nothing to hold it to")
            for c in comps:
                if NAME.fullmatch(c) and found and c not in found:
                    errs.append("krateo.io/provides-component %r is not the app.kubernetes.io/name of any Deployment in "
                                "the render (the render has: %s)" % (c, ", ".join(found)))
    d = a.get("krateo.io/definitions-chart")
    if d is not None:
        if not isinstance(d, str):
            errs.append("krateo.io/definitions-chart is %r: want chart names of our index, separated by commas, no spaces" % (d,))
        else:
            packs = names(d)
            for n in packs:
                if n == "":
                    errs.append("krateo.io/definitions-chart has an empty element (a stray or trailing comma): %r" % d)
                elif not CHART_NAME.fullmatch(n):
                    errs.append("krateo.io/definitions-chart has %r: not a chart name (lowercase letters, digits, '-'; "
                                "names separated by commas, no spaces)" % n)
                elif index is not None and n not in index:
                    errs.append("krateo.io/definitions-chart names %r, which is not a chart of the index" % n)
            named = [n for n in packs if n != ""]
            if len(set(named)) != len(named):
                errs.append("krateo.io/definitions-chart names a chart twice: %r" % d)
    s = a.get("krateo.io/setup")
    if s is not None:
        if not isinstance(s, str) or not s.strip():
            errs.append("krateo.io/setup is %r: want one sentence of plain text" % (s,))
        else:
            if len(s) > SETUP_MAX:
                errs.append("krateo.io/setup has %d characters, at most %d" % (len(s), SETUP_MAX))
            if "\n" in s.strip():
                errs.append("krateo.io/setup has more than one line: one sentence of plain text")
            if MARKDOWN.search(s):
                errs.append("krateo.io/setup holds Markdown (a backtick, *, [, ], <, >, __ or a heading, quote or list "
                            "start): plain text only")


def check_definitions(chart, render, errs, warns):
    """A chart of kind definitions (rule 25): a pack of CRDs, each carrying its appVersion. Only for that kind."""
    if render is None:
        errs.append("krateo.io/kind is definitions and no render was given: the CRDs cannot be checked "
                    "(usage: check_marketplace.py CHART_YAML VOCABULARY_YAML RENDER_YAML)")
        return
    ds = docs(render)
    crds = [d for d in ds if d.get("kind") == "CustomResourceDefinition"]
    if not crds:
        errs.append("krateo.io/kind is definitions and the render holds no CustomResourceDefinition")
    for w in sorted({d.get("kind") for d in ds if d.get("kind") in WORKLOADS}):
        errs.append("krateo.io/kind is definitions and the render holds a %s: a pack of definitions ships no workload; "
                    "a chart that runs a controller is kind operator" % w)
    app = str((chart or {}).get("appVersion") or "")
    if not VERSION.fullmatch(app):
        errs.append("a definitions chart's appVersion is %r: want major.minor.patch without v, it is the version of its CRDs"
                    % app)
        return
    for d in crds:
        n = (d.get("metadata") or {}).get("name", "?")
        v = (((d.get("metadata") or {}).get("annotations")) or {}).get("krateo.io/definitions-version")
        if v is None:
            errs.append("CRD %s has no krateo.io/definitions-version: every CRD of a definitions chart carries its "
                        "appVersion (%s)" % (n, app))
        elif str(v) != app:
            errs.append("CRD %s has krateo.io/definitions-version %r, the chart's appVersion is %r" % (n, v, app))
    # Which chart a CRD came from. Missing is a warning for now: packs published before this rule do not carry it.
    cname = str((chart or {}).get("name") or "")
    for d in crds:
        n = (d.get("metadata") or {}).get("name", "?")
        c = (((d.get("metadata") or {}).get("annotations")) or {}).get("krateo.io/definitions-chart")
        if c is None:
            warns.append("CRD %s has no krateo.io/definitions-chart: every CRD of a definitions chart names its chart (%s)"
                         % (n, cname))
        elif str(c) != cname:
            errs.append("CRD %s has krateo.io/definitions-chart %r, the chart is named %r" % (n, c, cname))


def check(chart, vocab, render=None, index=None, given_up=()):
    """(errors, warnings)."""
    a = (chart or {}).get("annotations") or {}
    errs, warns = [], []
    kind = a.get("krateo.io/kind")
    if kind not in vocab["kind"]:
        errs.append("krateo.io/kind is %r, allowed: %s" % (kind, ", ".join(vocab["kind"])))
    # Rule 25 applies to a chart that says so with its kind, and to no other: a chart with neither value gets nothing from it.
    if kind == "definitions":
        check_definitions(chart, render, errs, warns)
    if kind == "operator":
        check_operator(a, vocab, render, errs, warns, index)
    cname = str((chart or {}).get("name") or "")
    check_install_namespace(a, kind, errs, warns, cname)
    check_display_name(a, kind in ("operator", "outcome"), errs, warns, cname)
    check_deprecated(chart, a, errs, warns, index, given_up)
    if kind != "outcome":
        return errs, warns
    for key, voc in (("krateo.io/category", "category"), ("krateo.io/maturity", "maturity")):
        v = a.get(key)
        if v not in vocab[voc]:
            errs.append("%s is %r, allowed: %s" % (key, v, ", ".join(vocab[voc])))
    r = a.get("krateo.io/runs-on")
    if not r:
        errs.append("krateo.io/runs-on is missing (allowed: %s)" % ", ".join(vocab["runsOn"]))
    else:
        ids = str(r).split(",")
        for i in ids:
            if i not in vocab["runsOn"]:
                errs.append("krateo.io/runs-on has %r, allowed: %s (ids separated by commas, no spaces)" % (i, ", ".join(vocab["runsOn"])))
        if len(set(ids)) != len(ids):
            errs.append("krateo.io/runs-on names an id twice: %r" % r)
    return errs, warns


def self_test():
    vocab = {"kind": ["page-set", "outcome", "operator", "definitions"], "category": ["network", "environment"],
             "maturity": ["alpha", "beta"], "runsOn": ["github", "any-cluster"]}
    good = {"annotations": {"krateo.io/kind": "outcome", "krateo.io/category": "environment",
                            "krateo.io/maturity": "alpha", "krateo.io/runs-on": "any-cluster",
                            "krateo.io/display-name": "Example"}}
    assert check(good, vocab) == ([], []), "the good chart must pass"
    for key, bad in (("krateo.io/kind", "blueprint"), ("krateo.io/category", "security"), ("krateo.io/maturity", "stable"),
                     ("krateo.io/runs-on", "any-cluster, github"), ("krateo.io/runs-on", "github,github"),
                     ("krateo.io/runs-on", None)):
        c = {"annotations": dict(good["annotations"])}
        if bad is None:
            del c["annotations"][key]
        else:
            c["annotations"][key] = bad
        assert check(c, vocab)[0], "a planted fault must fail: %s=%r" % (key, bad)
    op = {"annotations": {"krateo.io/kind": "operator", "krateo.io/manages": "github,any-cluster",
                          "krateo.io/provides-component": "my-op", "krateo.io/setup": "Create the credentials Secret first.",
                          "krateo.io/display-name": "My operator", "krateo.io/install-namespace": "my-op"}}
    render = "kind: Deployment\nmetadata:\n  labels:\n    app.kubernetes.io/name: my-op\n"
    assert check(op, vocab, render) == ([], []), "the good operator must pass"
    assert check(op, vocab, render.replace("my-op", "other"))[0], "a wrong component name must fail against the render"
    assert check({"annotations": {"krateo.io/kind": "operator"}}, vocab)[1], "a missing manages must warn"
    assert not check({"annotations": {"krateo.io/kind": "operator"}}, vocab)[0], "a missing manages must not fail"
    for key, bad in (("krateo.io/manages", "ovh"), ("krateo.io/manages", "github,github"), ("krateo.io/setup", "a" * 201),
                     ("krateo.io/setup", "Use `kubectl`."), ("krateo.io/setup", "one\ntwo"),
                     ("krateo.io/definitions-chart", "Not A Name")):
        c = {"annotations": dict(op["annotations"])}
        c["annotations"][key] = bad
        assert check(c, vocab)[0], "a planted fault must fail: %s=%r" % (key, bad)
    pack = {"appVersion": "1.4.2", "annotations": {"krateo.io/kind": "definitions"}}
    crd = "kind: CustomResourceDefinition\nmetadata:\n  name: a.example.io\n  annotations:\n    krateo.io/definitions-version: %s\n"
    assert check(pack, vocab, crd % "1.4.2")[0] == [], "a right definitions chart must pass"
    assert any("1.3.0" in e for e in check(pack, vocab, crd % "1.3.0")[0]), "another version must fail"
    assert any("no krateo.io/definitions-version" in e for e in
               check(pack, vocab, "kind: CustomResourceDefinition\nmetadata:\n  name: a.example.io\n")[0]), "none must fail"
    assert check(pack, vocab, "kind: ConfigMap\n")[0], "no CRD must fail"
    assert check(pack, vocab, crd % "1.4.2" + "---\nkind: Deployment\n")[0], "a workload must fail"
    for good_dc in ("a-pack", "a-pack,b-pack"):
        c = {"annotations": dict(op["annotations"])}
        c["annotations"]["krateo.io/definitions-chart"] = good_dc
        assert check(c, vocab, render, {"a-pack", "b-pack"})[0] == [], "a definitions-chart list must pass: %s" % good_dc
    for bad_dc in ("a-pack,", "a-pack,,b-pack", "a-pack,a-pack", "a-pack,not-there", ",", 5):
        c = {"annotations": dict(op["annotations"])}
        c["annotations"]["krateo.io/definitions-chart"] = bad_dc
        assert check(c, vocab, render, {"a-pack", "b-pack"})[0], "a planted fault must fail: definitions-chart=%r" % (bad_dc,)
    ns = lambda kind, v: check({"annotations": {"krateo.io/kind": kind, "krateo.io/install-namespace": v}}, vocab)[0]
    assert not [e for e in ns("operator", "example-system") if "install-namespace" in e], "one label must pass"
    for bad_ns in ("Example", "a,b", "a b", "-a", "", 5):
        assert [e for e in ns("operator", bad_ns) if "install-namespace" in e], "install-namespace=%r must fail" % (bad_ns,)
    assert [e for e in ns("outcome", "example-system") if "install-namespace" in e], "wrong kind must fail"
    dn = lambda kind, v: check({"annotations": {"krateo.io/kind": kind, "krateo.io/display-name": v}}, vocab)
    assert not [e for e in dn("operator", "Example Operator")[0] if "display-name" in e], "a title must pass"
    for bad_dn in ("x" * 61, "one\ntwo", "Use `x`", "**b**"):
        assert [e for e in dn("operator", bad_dn)[0] if "display-name" in e], "operator display-name=%r must fail" % bad_dn
        assert not [e for e in dn("definitions", bad_dn)[0] if "display-name" in e], "other kinds only warn"
        assert [w for w in dn("definitions", bad_dn)[1] if "display-name" in w], "other kinds warn"
    assert [w for w in dn("operator", None)[1] if "display-name" in w], "operator without a title warns"
    assert [w for w in dn("outcome", None)[1] if "display-name" in w], "outcome without a title warns"
    assert not [w for w in dn("page-set", None)[1] if "display-name" in w], "another kind without a title is not warned"
    assert [w for w in dn("definitions", None)[1] if "install-namespace" in w], "a missing install-namespace warns"
    assert not [w for w in dn("outcome", None)[1] if "install-namespace" in w], "an outcome has no install-namespace to miss"
    old = {"appVersion": "1.0.0", "annotations": {"krateo.io/kind": "page-set"}}
    assert check(old, vocab, "kind: CustomResourceDefinition\nmetadata:\n  name: a.example.io\n") == ([], []), \
        "a chart of another kind is not looked at by rule 25"
    dep = lambda flag, extra=None, given_up=(): check(
        dict({"name": "old-one", "annotations": dict({"krateo.io/kind": "page-set"}, **(extra or {}))},
             **({} if flag is None else {"deprecated": flag})), vocab, None, {"old-one", "new-one"}, given_up)
    why, successor = "krateo.io/deprecated-reason", "krateo.io/deprecated-successor"
    assert dep(None) == dep(False) == dep(True) == ([], []), "the field alone must pass, and so must a chart without it"
    assert dep(True, {why: "Its maker stopped.", successor: "new-one"}) == ([], []), "all three must pass"
    for flag, extra in ((None, {why: "x"}), (False, {successor: "new-one"}), ("true", {}), (True, {why: "x" * 201}),
                        (True, {why: "a\nb"}), (True, {why: "Use `x`"}), (True, {why: ""}), (True, {successor: "old-one"}),
                        (True, {successor: "nowhere"}), (True, {successor: "new-one,other"}), (True, {successor: "new-one\n"})):
        assert dep(flag, extra)[0], "a planted fault must fail: deprecated=%r %r" % (flag, extra)
    assert dep(True, {successor: "new-one"}, {"new-one"})[1], "a successor that is given up must warn"
    assert given_up_charts({"a": [{"version": "1.9.0"}, {"version": "1.10.0", "deprecated": True}],
                            "b": [{"version": "2.0.0-rc.1", "deprecated": True}, {"version": "1.0.0"}],
                            "c": [{"version": "1.0.0", "deprecated": True}, {"version": "1.1.0"}], "d": []}) == {"a"}, \
        "the highest released version decides, not a pre-release, an older version or the order in the index"
    print("check_marketplace self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    argv = sys.argv[1:]
    index, given_up = None, set()
    if "--index" in argv:
        i = argv.index("--index")
        if i + 1 >= len(argv):
            sys.exit(__doc__)
        loaded = yaml.safe_load(open(argv[i + 1]))
        index = set((loaded.get("entries") or {}).keys()) if isinstance(loaded, dict) else {str(x) for x in (loaded or [])}
        if isinstance(loaded, dict):
            given_up = given_up_charts(loaded.get("entries"))
        del argv[i:i + 2]
    if len(argv) not in (2, 3):
        sys.exit(__doc__)
    chart = yaml.safe_load(open(argv[0]))
    render = open(argv[2]).read() if len(argv) == 3 else None
    try:
        errs, warns = check(chart, yaml.safe_load(open(argv[1])), render, index, given_up)
    except yaml.YAMLError as e:  # an unreadable render is a failure, never a pass
        print("::error::the render cannot be read as YAML: " + str(e).splitlines()[0])
        sys.exit(1)
    for w in warns:
        print("::warning::" + w)
    for e in errs:
        print("::error::" + e)
    sys.exit(1 if errs else 0)
