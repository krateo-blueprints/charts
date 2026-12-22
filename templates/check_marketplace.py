#!/usr/bin/env python3
"""The Marketplace annotations of Chart.yaml are values of the closed vocabulary (PUBLISHING.md rules 17, 18, 19, 24).

usage: check_marketplace.py CHART_YAML VOCABULARY_YAML
       check_marketplace.py --self-test
VOCABULARY_YAML is vocabulary/marketplace.yaml of krateo-blueprints/charts; CI fetches it at a pinned commit, never from a
branch. Exit 0 when the chart is right; exit 1 with one ::error:: line per fault.
An outcome (krateo.io/kind: outcome) must carry a category, a maturity and a runs-on, each from the vocabulary.
"""
import sys

import yaml


def check(chart, vocab):
    a = (chart or {}).get("annotations") or {}
    errs = []
    kind = a.get("krateo.io/kind")
    if kind not in vocab["kind"]:
        errs.append("krateo.io/kind is %r, allowed: %s" % (kind, ", ".join(vocab["kind"])))
    if kind != "outcome":
        return errs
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
    return errs


def self_test():
    vocab = {"kind": ["page-set", "outcome"], "category": ["network", "environment"], "maturity": ["alpha", "beta"],
             "runsOn": ["github", "any-cluster"]}
    good = {"annotations": {"krateo.io/kind": "outcome", "krateo.io/category": "environment",
                            "krateo.io/maturity": "alpha", "krateo.io/runs-on": "any-cluster"}}
    assert check(good, vocab) == [], "the good chart must pass"
    for key, bad in (("krateo.io/kind", "blueprint"), ("krateo.io/category", "security"), ("krateo.io/maturity", "stable"),
                     ("krateo.io/runs-on", "any-cluster, github"), ("krateo.io/runs-on", "github,github"),
                     ("krateo.io/runs-on", None)):
        c = {"annotations": dict(good["annotations"])}
        if bad is None:
            del c["annotations"][key]
        else:
            c["annotations"][key] = bad
        assert check(c, vocab), "a planted fault must fail: %s=%r" % (key, bad)
    print("check_marketplace self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    chart = yaml.safe_load(open(sys.argv[1]))
    errs = check(chart, yaml.safe_load(open(sys.argv[2])))
    for e in errs:
        print("::error::" + e)
    sys.exit(1 if errs else 0)
