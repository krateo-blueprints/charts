#!/usr/bin/env python3
"""Writes vocabulary/known-charts.txt: the names of the charts the requires-check treats as real.

A name is listed when it is
  - a chart of the Marketplace indexes this repository publishes (blueprints and operators), or
  - a component an operator chart names in `krateo.io/provides-component` (rules 21 and 25: in `requires-<name>-crd`
    the name is such a component, not a chart), or
  - the `name:` of a first-class Chart.yaml in a PUBLIC repository of krateo-platformops or krateo-blueprints
    (a vendored subchart and the example, test and docs directories are not read, as in the requires-check).
The components come from the charts' own annotations, not from a chart that happens to share the name.
Private repositories are never read, so no name of theirs can land in the file.

Usage: refresh-known-charts.py OUTPUT_FILE
Env:   GITHUB_TOKEN (optional) raises the API limit; nothing is written with it.
Standard library only. The output is sorted and carries no date, so a run that finds nothing new changes nothing.
"""
import concurrent.futures
import json
import os
import re
import sys
import urllib.error
import urllib.request

ORGS = ("krateo-platformops", "krateo-blueprints")
INDEXES = ("https://krateo-blueprints.github.io/charts/blueprints/index.yaml",
           "https://krateo-blueprints.github.io/charts/operators/index.yaml")
PRUNE = {".git", "node_modules", "examples", "example", "__fixtures__", "fixtures", "testdata", "test", "tests",
         "e2e", "sample", "samples", "docs"}
NAME = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")


def get(url, accept=None, tries=4):
    headers = {"User-Agent": "krateo-known-charts"}
    if accept:
        headers["Accept"] = accept
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = "Bearer " + token
    last = None
    for _ in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            last = e
        except Exception as e:  # network trouble: try again, then fail loudly
            last = e
    raise RuntimeError("cannot read %s: %s" % (url, last))


def index_names(text):
    """Chart names of a Helm index.yaml: the keys directly under `entries:`."""
    out, inside = set(), False
    for line in text.splitlines():
        if line.startswith("entries:"):
            inside = True
            continue
        if inside:
            if line and not line.startswith(" "):
                break
            m = re.match(r"^  ([A-Za-z0-9._-]+):\s*$", line)
            if m:
                out.add(m.group(1))
    return out


def first_class(paths):
    """Chart.yaml paths that are charts of their own, the way the requires-check finds them."""
    have = set(paths)
    keep = []
    for p in paths:
        parts = p.split("/")
        if parts[-1] != "Chart.yaml" or any(x in PRUNE for x in parts[:-1]):
            continue
        parent = parts[:-1]
        if len(parent) >= 2 and parent[-2] == "charts" and "/".join(parent[:-2] + ["Chart.yaml"]) in have:
            continue  # a vendored subchart
        keep.append(p)
    return keep


def chart_name(text):
    m = re.search(r"^name:\s*[\"']?([^\s\"'#]+)", text, re.M)
    return m.group(1) if m else None


def provided_components(text):
    """The names in krateo.io/provides-component (a comma-separated list) of one Chart.yaml."""
    out = set()
    for m in re.finditer(r"^[ \t]+krateo\.io/provides-component:[ \t]*[\"']?([^\"'#\n]*)", text, re.M):
        out |= {x.strip() for x in m.group(1).split(",") if x.strip()}
    return out


def names_in_chart(text):
    """Every name one Chart.yaml makes known: its own name and the components it provides."""
    n = chart_name(text)
    return ({n} if n else set()) | provided_components(text)


def repo_names(repo):
    tree = json.loads(get("https://api.github.com/repos/%s/git/trees/HEAD?recursive=1" % repo))
    if tree.get("truncated"):
        # GitHub cuts the answer for a very large tree; names after the cut would be missing without a word.
        raise RuntimeError("the file list of %s is truncated by GitHub; refusing to write a list that may miss charts" % repo)
    paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]
    names = set()
    for p in first_class(paths):
        names |= names_in_chart(get("https://raw.githubusercontent.com/%s/HEAD/%s" % (repo, p)))
    return names


def main(argv):
    names = set()
    for url in INDEXES:
        got = index_names(get(url))
        if not got:
            raise RuntimeError("the index %s lists no chart; refusing to write a list from it" % url)
        names |= got
    repos = []
    for org in ORGS:
        page = 1
        while True:
            batch = json.loads(get("https://api.github.com/orgs/%s/repos?type=public&per_page=100&page=%d" % (org, page)))
            repos += [r["full_name"] for r in batch if not r.get("private")]
            if len(batch) < 100:
                break
            page += 1
    if not repos:
        raise RuntimeError("no public repository listed; refusing to write a list from nothing")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for found in ex.map(repo_names, sorted(repos)):
            names |= found
    names = {n for n in names if NAME.match(n)}
    with open(argv[1], "w") as f:
        f.write("# Generated by .github/scripts/refresh-known-charts.py (workflow refresh-known-charts); do not edit by hand.\n"
                "# The names the requires-check treats as real (PUBLISHING.md rule 21): every chart of the Marketplace indexes,\n"
                "# every first-class chart of a public repository of krateo-platformops or krateo-blueprints, and every\n"
                "# component such a chart names in krateo.io/provides-component. Someone else's charts, and components\n"
                "# that no chart of ours declares, go in third-party-charts.txt, with a reason.\n")
        for n in sorted(names):
            f.write(n + "\n")
    print("wrote %d chart names from %d public repositories to %s" % (len(names), len(repos), argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
