#!/usr/bin/env python3
"""vocabulary/marketplace.yaml must equal the values PUBLISHING.md rules 17 to 19 and 24 define, in both directions.

usage: run.py VOCABULARY_YAML PUBLISHING_MD
Exit 0 when equal; exit 1 with one line per difference; exit 1 when a key extracts nothing from either side.

Extraction from PUBLISHING.md (each is scoped to its own numbered rule, so a backticked word elsewhere is ignored):
  category  the first cell of every table row `| `value` | ... |` inside rule 18
  maturity  the backticked words of rule 19's heading, "`krateo.io/maturity` is `a`, `b` or `c`, unchanged."
  kind      the backticked words of the sentence "The values are `a` (rule 2) and `b`." inside rule 17
  runsOn    the first cell of every table row `| `value` | ... |` inside rule 24
"""
import re
import sys

KEYS = ("kind", "category", "maturity", "runsOn")


def rule(md, n):
    m = re.search(r"^%d\. \*\*.*?(?=^\d+\. \*\*|^## )" % n, md, re.S | re.M)
    if not m:
        sys.exit("FAIL: rule %d not found in PUBLISHING.md" % n)
    return m.group(0)


def ticks(s):
    return re.findall(r"`([^`]+)`", s)


def from_publishing(md):
    r17, r18, r19, r24 = rule(md, 17), rule(md, 18), rule(md, 19), rule(md, 24)
    out = {}
    out["category"] = re.findall(r"^\s*\| `([a-z][a-z0-9-]*)` \|", r18, re.M)
    out["runsOn"] = re.findall(r"^\s*\| `([a-z][a-z0-9-]*)` \|", r24, re.M)
    h = re.match(r"19\. \*\*`krateo\.io/maturity` is ((?:`[a-z]+`(?:, | or )?)+), unchanged\.", r19)
    out["maturity"] = ticks(h.group(1)) if h else []
    s = re.search(r"The values are (.*?)\.(?:\s|$)", " ".join(r17.split()))
    out["kind"] = ticks(s.group(1)) if s else []
    return out


def from_yaml(text):
    out, key = {}, None
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if m := re.fullmatch(r"([a-zA-Z]+):", line):
            key = m.group(1)
            out[key] = []
        elif m := re.fullmatch(r"  - ([a-z][a-z0-9-]*)", line):
            if key is None:
                sys.exit("FAIL: marketplace.yaml line %d: list item before a key" % n)
            out[key].append(m.group(1))
        else:
            sys.exit("FAIL: marketplace.yaml line %d: not a flat list of strings: %r" % (n, line))
    return out


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    y = from_yaml(open(sys.argv[1]).read())
    p = from_publishing(open(sys.argv[2]).read())
    bad = []
    for k in KEYS:
        if not p.get(k):
            bad.append("FAIL: %s: extracted NOTHING from PUBLISHING.md (format changed?)" % k)
        if not y.get(k):
            bad.append("FAIL: %s: no values in the vocabulary file" % k)
        for v in sorted(set(p.get(k, [])) - set(y.get(k, []))):
            bad.append("FAIL: %s: `%s` is in PUBLISHING.md and missing from the file" % (k, v))
        for v in sorted(set(y.get(k, [])) - set(p.get(k, []))):
            bad.append("FAIL: %s: `%s` is in the file and missing from PUBLISHING.md" % (k, v))
        if len(y.get(k, [])) != len(set(y.get(k, []))):
            bad.append("FAIL: %s: duplicate value in the file" % k)
    for k in sorted(set(y) - set(KEYS)):
        bad.append("FAIL: unexpected key in the file: %s" % k)
    if bad:
        print("\n".join(bad))
        sys.exit(1)
    print("OK: " + "; ".join("%s=%s" % (k, ",".join(y[k])) for k in KEYS))


main()
