#!/usr/bin/env python3
"""The krateo.io/requires-* check (PUBLISHING.md rule 21) as ONE definition.

Usage: check.py [DIR]      DIR defaults to the current directory.
Env:   REQUIRES_WARNINGS_FAIL=1 makes a warning exit non-zero (the default is that it does not).

Finds every first-class chart under DIR the way krateo-platformops/.github release-oci does (a Chart.yaml that is
not a vendored subchart, pruning examples, fixtures, tests and docs), reads its krateo.io/requires-* annotations
and:

  - REFUSES (::error::, exit 1) a value that cannot be valid under any reading:
      requires-crd         an element that is not <plural>.<group> (the name `kubectl get crd` prints)
      requires-provider    an element that is not <plural>.<group>
      requires-namespace   an element that is not a lowercase DNS label
      requires-<chart>     a value with no numeric version component (rule 21 does not validate the range grammar)
      requires-target      always, while its vocabulary is empty
      any of the above     a value that is not a string
  - WARNS (::warning::) about a near miss of a reserved word (requires-CRD, requires_crd, requires-crds,
    requires-namespaces, requires-providers, requires-targets) or of the CRD-pack ending (requires-<x>-crds),
    naming the key it likely meant, and about a requires-<x>-crd range the portal would not understand.
  - WARNS (::warning::) about a `requires-<name>` whose name is no chart we know: it is in neither vocabulary/known-charts.txt
    (generated: every chart published to the Marketplace indexes or found in a public repository of krateo-platformops
    and krateo-blueprints) nor vocabulary/third-party-charts.txt (kept by hand, one reason per line). A pack key
    `requires-<name>-crd` is judged by `<name>`. The check reads only those two files, never the network. A file that is
    missing or has no entry fails the check: a list that cannot be read must not look like "every name is known".
  - never validates more than that: a -reason value, and a chart-name range's grammar (a CRD pack's -crd range excepted: it is warned), are not looked at.

It prints each chart it looked at and how many annotations it read, so "no findings" and "never ran" differ. Finding
no chart at all is a failure. Needs python3 and PyYAML.
"""
import os
import re
import sys

import yaml

PREFIX = "krateo.io/"
RESERVED = ("crd", "namespace", "provider", "target")
# What Kubernetes calls a DNS-1123 label and a DNS-1123 subdomain.
LABEL = r"[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?"
SUBDOMAIN = r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*"
PLURAL_GROUP = re.compile(r"^" + LABEL + r"\." + SUBDOMAIN + r"$")
NAMESPACE = re.compile(r"^" + LABEL + r"$")
# A numeric version component: a run of digits that is not part of a longer word (pods.v1 has none).
NUMERIC_COMPONENT = re.compile(r"(?<![A-Za-z0-9])[0-9]+(?![A-Za-z0-9])")
PRUNE = {".git", "node_modules", "examples", "example", "__fixtures__", "fixtures", "testdata", "test", "tests",
         "e2e", "sample", "samples", "docs"}


def vocabulary_dir():
    """vocabulary/ of the repository this script lives in (.github/actions/requires-check/check.py), or the directory
    named by REQUIRES_VOCABULARY (the self-test points it at its own files)."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.environ.get("REQUIRES_VOCABULARY") or os.path.join(here, "..", "..", "..", "vocabulary")


def read_names(path, need_reason):
    """(names, problems) of one list file: one name per line, '#' starts a comment. In the hand-kept file every name needs
    its reason, written after the '#'. Problems make the check fail; an empty or missing list is one of them."""
    names, problems = set(), []
    try:
        lines = open(path).read().splitlines()
    except OSError as e:
        return names, ["%s cannot be read (%s)" % (path, e.strerror or "error")]
    for n, line in enumerate(lines, 1):
        body, _, reason = line.partition("#")
        body = body.strip()
        if not body:
            continue
        if not re.fullmatch(LABEL, body):
            problems.append("%s line %d: '%s' is not a chart name" % (path, n, body))
        elif need_reason and not reason.strip():
            problems.append("%s line %d: '%s' has no reason after '#'" % (path, n, body))
        else:
            names.add(body)
    if not names and not problems:
        problems.append("%s has no entry: an empty list would warn about every name, or none" % path)
    return names, problems


def load_known():
    """(known names, problems): the generated list and the hand-kept list of third-party charts."""
    d = vocabulary_dir()
    ours, p1 = read_names(os.path.join(d, "known-charts.txt"), False)
    theirs, p2 = read_names(os.path.join(d, "third-party-charts.txt"), True)
    return ours | theirs, p1 + p2


def elements(value):
    """The comma-separated elements of a list value, each stripped. An empty element is kept as ''."""
    return [e.strip() for e in value.split(",")]


def check_list(form, value):
    """Problems with a comma-separated value of a reserved form; [] when it is fine."""
    if form == "namespace":
        ok, want = NAMESPACE, "a lowercase DNS label (letters, digits and '-', at most 63)"
    else:
        ok, want = PLURAL_GROUP, "<plural>.<group>, as `kubectl get crd` writes it"
    out = []
    els = elements(value)
    for e in els:
        if not e:
            out.append("has an empty element (a stray or trailing comma)")
        elif not ok.match(e):
            out.append("element '%s' is not %s" % (e, want))
    return out


# The version range a portal understands (rule 21): comparisons joined by commas, each operator then a version.
RANGE = re.compile(r"^\s*(>=|<=|==|!=|>|<|=)\s*v?[0-9]+(\.[0-9]+){0,2}(-[0-9A-Za-z.-]+)?"
                   r"(\s*,\s*(>=|<=|==|!=|>|<|=)\s*v?[0-9]+(\.[0-9]+){0,2}(-[0-9A-Za-z.-]+)?)*\s*$")


def near_miss(key):
    """The reserved key a near miss most likely meant, or None. `key` has no krateo.io/ prefix."""
    if key in ("requires-" + r for r in RESERVED) or key in ("requires-" + r + "-reason" for r in RESERVED):
        return None
    norm = key.lower().replace("_", "-")
    m = re.match(r"^requires-(.+)-crds(-reason)?$", norm)
    if m:
        return "requires-%s-crd%s" % (m.group(1), m.group(2) or "")
    m = re.match(r"^requires-(.+?)(-reason)?$", norm)
    if not m:
        return None
    word, suffix = m.group(1), m.group(2) or ""
    for r in RESERVED:
        if word in (r, r + "s"):
            return "requires-%s%s" % (r, suffix)
    return None


def check_chart(path, annotations, known=None):
    """(errors, warnings, n_read) for one chart's annotations. `known` is the set of chart names; None skips the name check."""
    errors, warnings, n = [], [], 0
    for full, value in annotations.items():
        if not isinstance(full, str) or not full.lower().startswith(PREFIX + "requires"):
            continue
        key = full[len(PREFIX):]
        n += 1
        hint = near_miss(key)
        if hint:
            warnings.append("%s: '%s' is not a reserved key; it names a chart called '%s'. Did you mean '%s%s'?"
                            % (path, full, key[len("requires-"):], PREFIX, hint))
        if key.endswith("-reason") or key.startswith("requires_") or not key.startswith("requires-"):
            continue  # a reason is free text; the near miss above is all there is to say about the rest
        rest = key[len("requires-"):]
        if known is not None and not hint and rest not in RESERVED:
            name = rest[:-len("-crd")] if rest.endswith("-crd") and rest != "crd" else rest
            if name not in known:
                warnings.append("%s: '%s' names a chart or component called '%s', which is in neither vocabulary/known-charts.txt nor "
                                "vocabulary/third-party-charts.txt. If you meant a CRD, a namespace or a provider, the reserved "
                                "keys are requires-crd, requires-namespace and requires-provider; a chart that is real but new "
                                "is listed when the list is next refreshed, one of someone else's is added to the second file"
                                % (path, full, name))
        if not isinstance(value, str):
            errors.append("%s: %s must be a string, got %s" % (path, full, type(value).__name__))
            continue
        if rest == "target":
            errors.append("%s: %s is refused: the form is reserved, and no target value has shipped with its "
                          "checker yet (PUBLISHING.md rule 21)" % (path, full))
        elif rest in ("crd", "namespace", "provider"):
            for p in check_list(rest, value):
                errors.append("%s: %s %s" % (path, full, p))
        elif rest.endswith("-crd") and rest != "crd":
            # The version of a CRD pack: the portal checks it against krateo.io/definitions-version (rule 25).
            if not NUMERIC_COMPONENT.search(value):
                errors.append("%s: %s: '%s' cannot be a version range under any reading (no numeric version component)"
                              % (path, full, value))
            elif not RANGE.match(value):
                warnings.append("%s: %s: range not understood: '%s'. The portal reads comparisons separated by commas, "
                                "for example '>= 1.2.0, < 2.0.0'; anything else it shows as \"range not understood\""
                                % (path, full, value))
        elif not NUMERIC_COMPONENT.search(value):
            errors.append("%s: %s: '%s' cannot be a version range under any reading (no numeric version "
                          "component). The key names a chart called '%s'; if you meant a CRD, a namespace or a "
                          "provider, the reserved keys are requires-crd, requires-namespace and requires-provider"
                          % (path, full, value, rest))
    return errors, warnings, n


def charts(root):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in PRUNE)
        if "Chart.yaml" not in files:
            continue
        parent = os.path.dirname(os.path.abspath(dirpath))
        if os.path.basename(parent) == "charts" and os.path.exists(os.path.join(os.path.dirname(parent), "Chart.yaml")):
            continue  # a vendored subchart
        yield dirpath


def main(argv):
    root = argv[1] if len(argv) > 1 else "."
    n_err = n_warn = n_chart = 0
    known, problems = load_known()
    for m in problems:
        print("::error::%s" % m)
    if problems:
        return 1
    for d in sorted(charts(root)):
        path = os.path.relpath(os.path.join(d, "Chart.yaml"), root)
        n_chart += 1
        try:
            with open(os.path.join(d, "Chart.yaml")) as f:
                doc = yaml.safe_load(f) or {}
        except Exception as e:  # unreadable is a failure, never a pass
            print("::error file=%s::Chart.yaml cannot be read: %s" % (path, str(e).splitlines()[0]))
            n_err += 1
            continue
        ann = doc.get("annotations") if isinstance(doc, dict) else None
        errors, warnings, n = check_chart(path, ann if isinstance(ann, dict) else {}, known)
        for m in errors:
            print("::error file=%s::%s" % (path, m))
        for m in warnings:
            print("::warning file=%s::%s" % (path, m))
        n_err += len(errors)
        n_warn += len(warnings)
        print("requires-check: %s: read %d krateo.io/requires* annotation(s): %d refused, %d warned"
              % (path, n, len(errors), len(warnings)))
    if n_chart == 0:
        print("::error::requires-check found no Chart.yaml under %s: it checked nothing, which is not a pass" % root)
        return 1
    print("requires-check: %d chart(s), %d refused, %d warned" % (n_chart, n_err, n_warn))
    if n_err or (n_warn and os.environ.get("REQUIRES_WARNINGS_FAIL") == "1"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
