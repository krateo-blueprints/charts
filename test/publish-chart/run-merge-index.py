#!/usr/bin/env python3
"""publish-chart writes each channel's entry to that channel's own index, and `pages` is a channel (rule 2).

The index is gh-pages/<channel>/index.yaml, served at https://krateo-blueprints.github.io/charts/<channel>/index.yaml.
Here the "Validate channel" and "Merge the index and push" steps' own shell, read out of publish-chart.yaml, runs
against a local bare repository standing in for the index repository (git's url.insteadOf rewrite, so the step's own
clone and push URLs are used as written) and a real `helm repo index`:
  - blueprints, operators and pages are each accepted; a made-up channel and an empty one are refused;
  - a chart sent to a channel appears in that channel's index, at the store's release URL, with its annotations;
  - the same event changes no other channel's index byte for no other path (a pages event writes neither blueprints
    nor operators, and a blueprints event does not write pages);
  - the first publish to a channel that has no index yet creates it (pages starts that way on gh-pages).
Every case is then run against a mutant, and must FAIL there, so a green run is not vacuous: the step writing every
channel's entry to blueprints, and a channel list that has lost `pages`. A mutation that does not apply is VOID.
The tested channels are read from the workflow's own channel list, so a channel added there without a case here fails.

Needs bash, git, mikefarah yq and helm (to package and to index).
"""
import os
import re
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "publish-chart.yaml")
VALIDATE = "Validate channel"
MERGE = "Merge the index and push (never rebuild it; retry on a concurrent publish)"
CHANNELS = ("blueprints", "operators", "pages")
INDEX_REPO_URL = "https://github.com/krateo-blueprints/charts"
STORE = "https://store.invalid"
NAME, VERSION = "demo", "1.0.0"
SEED = ("apiVersion: v1\nentries:\n  seeded-{c}:\n    - name: seeded-{c}\n      version: 0.1.0\n"
        "      urls:\n        - https://store.invalid/seeded-{c}-0.1.0/seeded-{c}-0.1.0.tgz\n")


def void(msg):
    print("VOID: " + msg)
    sys.exit(2)


def step(name):
    found = [s["run"] for s in yaml.safe_load(open(WORKFLOW))["jobs"]["publish"]["steps"] if s.get("name") == name]
    if len(found) != 1:
        void(f"publish-chart.yaml has {len(found)} steps named {name!r}, not one")
    return found[0]


def sh(args, cwd, env=None, check=True):
    e = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    e.update(env or {})
    return subprocess.run(args, cwd=cwd, env=e, capture_output=True, text=True, check=check)


def seed_index_repo(tmp, channels_with_index):
    """A bare repository whose gh-pages holds an index for each of channels_with_index."""
    work = os.path.join(tmp, "seed")
    os.makedirs(work)
    sh(["git", "-c", "init.defaultBranch=gh-pages", "init", "-q"], work)
    open(os.path.join(work, ".nojekyll"), "w").close()
    for c in channels_with_index:
        os.makedirs(os.path.join(work, c))
        open(os.path.join(work, c, "index.yaml"), "w").write(SEED.format(c=c))
    sh(["git", "add", "-A"], work)
    sh(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed"], work)
    bare = os.path.join(tmp, "index.git")
    sh(["git", "clone", "-q", "--bare", work, bare], tmp)
    return bare


def publish(script, channel, kind, with_pages_index=False):
    """Run the merge step for one chart sent to `channel`; return (exit code, output, files changed, new files)."""
    with tempfile.TemporaryDirectory() as tmp:
        have = ("blueprints", "operators") + (("pages",) if with_pages_index else ())
        bare = seed_index_repo(tmp, have)
        src = os.path.join(tmp, "src", NAME)
        os.makedirs(src)
        ann = f"annotations:\n  krateo.io/kind: {kind}\n" if kind else ""
        open(os.path.join(src, "Chart.yaml"), "w").write(f"apiVersion: v2\nname: {NAME}\nversion: {VERSION}\n{ann}")
        os.makedirs(os.path.join(tmp, "run", "dist"))
        sh(["helm", "package", src, "--destination", os.path.join(tmp, "run", "dist")], tmp)
        env = dict(CHANNEL=channel, SRC="krateo-blueprints/demo-kog", RELEASES_BASE=STORE,
                   GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"url.{bare}.insteadOf", GIT_CONFIG_VALUE_0=INDEX_REPO_URL)
        r = sh(["bash", "-c", script.replace("${{ inputs.git_tag }}", "v1")], os.path.join(tmp, "run"), env, check=False)
        check = os.path.join(tmp, "check")
        sh(["git", "clone", "-q", bare, check], tmp)
        log = sh(["git", "log", "--format=%s"], check).stdout.split("\n")
        changed = sh(["git", "diff", "--name-only", "HEAD~1", "HEAD"], check).stdout.split() if len(log) > 2 else []
        indexes = {}
        for c in CHANNELS:
            p = os.path.join(check, c, "index.yaml")
            indexes[c] = yaml.safe_load(open(p)) if os.path.exists(p) else None
        return r.returncode, r.stdout + r.stderr, changed, indexes


def validate(script, channel):
    r = subprocess.run(["bash", "-c", script], env=dict(os.environ, CHANNEL=channel), capture_output=True, text=True)
    return r.returncode


def expect_publish(script, channel, with_pages_index):
    """Return the list of things wrong with publishing a chart to `channel` ([] when it is right)."""
    kind = "page-set" if channel == "pages" else None
    rc, out, changed, idx = publish(script, channel, kind, with_pages_index)
    bad = []
    if rc != 0:
        return [f"exit {rc}\n{out}"]
    if changed != [f"{channel}/index.yaml"]:
        bad.append(f"changed {changed}, wanted only ['{channel}/index.yaml']")
    mine = (idx[channel] or {}).get("entries", {}).get(NAME, [])
    if [e.get("version") for e in mine] != [VERSION]:
        bad.append(f"{channel} index lists {NAME} at {[e.get('version') for e in mine]}, wanted ['{VERSION}']")
    elif mine[0]["urls"] != [f"{STORE}/{NAME}-{VERSION}/{NAME}-{VERSION}.tgz"]:
        bad.append(f"url is {mine[0]['urls']}")
    elif kind and mine[0].get("annotations", {}).get("krateo.io/kind") != kind:
        bad.append("the entry lost its krateo.io/kind annotation")
    if f"seeded-{channel}" not in (idx[channel] or {}).get("entries", {}) and (channel != "pages" or with_pages_index):
        bad.append("the merge dropped an entry that was already indexed")
    for other in CHANNELS:
        if other != channel and idx[other] and NAME in idx[other].get("entries", {}):
            bad.append(f"{NAME} also landed in the {other} index")
        if other != channel and other == "pages" and idx[other] is not None and not with_pages_index:
            bad.append("a pages index appeared on a non-pages event")
    return bad


def main():
    validate_step, merge_step = step(VALIDATE), step(MERGE)
    # Coverage guard: the channels the workflow accepts are exactly the ones tested here.
    m = re.search(r"case \"\$CHANNEL\" in\s*\n\s*([a-z|]+)\)", validate_step)
    accepted = tuple(sorted(m.group(1).split("|"))) if m else ()
    if accepted != tuple(sorted(CHANNELS)):
        print(f"FAIL: the workflow accepts {accepted}, this test covers {tuple(sorted(CHANNELS))}")
        sys.exit(1)
    bad, ran = [], 0

    def check(label, problems):
        nonlocal ran
        ran += 1
        print(f"  {'ok  ' if not problems else 'FAIL'} {label}")
        if problems:
            bad.append(f"{label}: " + "; ".join(problems))

    for c in CHANNELS:
        check(f"validate accepts {c}", [] if validate(validate_step, c) == 0 else ["refused"])
    for c in ("blueprint", "pagess", "nosuchchannel", ""):
        check(f"validate refuses {c!r}", [] if validate(validate_step, c) != 0 else ["accepted"])
    for c in CHANNELS:
        check(f"a {c} event writes {c}/index.yaml and nothing else", expect_publish(merge_step, c, c != "pages"))
    check("the first pages event creates pages/index.yaml and touches no other index", expect_publish(merge_step, "pages", False))
    check("a pages event merges into an existing pages index", expect_publish(merge_step, "pages", True))

    # Non-vacuity: each mutant must be caught by the cases above.
    mutants = [
        ("every entry written to blueprints", merge_step, 'IDX="index-clone/${CHANNEL}/index.yaml"',
         'IDX="index-clone/blueprints/index.yaml"'),
        ("a pages event grouped with operators", merge_step, 'IDX="index-clone/${CHANNEL}/index.yaml"',
         'IDX="index-clone/$([ "$CHANNEL" = pages ] && echo operators || echo "$CHANNEL")/index.yaml"'),
    ]
    for label, script, old, new in mutants:
        if script.count(old) != 1:
            void(f"{label}: the text its mutation replaces is in the step {script.count(old)} times, not once: {old}")
        caught = bool(expect_publish(script.replace(old, new), "pages", False))
        check(f"mutant caught: {label}", [] if caught else ["a pages event still passed"])
    old = "blueprints|operators|pages)"
    if validate_step.count(old) != 1:
        void(f"the channel list is in the step {validate_step.count(old)} times, not once")
    check("mutant caught: a channel list without pages", [] if validate(validate_step.replace(old, "blueprints|operators)"), "pages") != 0 else ["pages still accepted"])
    if bad:
        print("\n".join("FAIL: " + x for x in bad))
        sys.exit(1)
    print(f"OK: {ran} checks; each channel's event writes its own index and nothing else, and pages is accepted")


if __name__ == "__main__":
    main()
