#!/usr/bin/env python3
"""Run pinned-uses.yaml's check step against generated workflow files and check each verdict.

The step's shell is read out of the workflow file itself, so this tests the bytes callers run. Each case
writes a .github/workflows/ directory into a temporary repository and runs the step there, the way the job
runs it in a caller's checkout.

Then the mutations. The script carries marked blocks: `sha-check`, `comment-check` and, inside it,
`float-form` (the float as a first-class comment form), `inherit-check`, `float-accept` (which accepts a
recorded float) and, inside it, the refusals `float-date`, `float-reason`, `float-owner`, `float-publisher`,
`float-sha` and `float-branch`; and for rule 14, `action-scope` (the shared chart-push action is checked),
`action-sha`, `action-comment`, `bare-push` and `push-comment` (a commented line is not a push), `float-reusable`, and
`script-scan` (a bare push in any *.sh in the checkout, 1.4.1). Each is deleted in turn, and the cases that block exists for must flip to the
opposite verdict: a refused case to passing, an accepted float to refused. Where a case names the reason the
mutant must be caught for (`mutant_text`), the mutant's output must say it. A case whose verdict a mutant
leaves unchanged is decided by something else, so it would prove nothing about that block, and this fails.
Every block must have at least one case.

One more mutant replaces `inherit-check` with the text search that misread the 44 krateo-blueprints callers
of release-notes.yaml on 2026-11-18: it counted every file containing `secrets: inherit`, including the
callers that pass secrets by name and quote `secrets: inherit` in the comment explaining why. The cases marked
`naive` must be refused by that mutant, so they are shown to test the difference between the key and a
mention of it.

1.4.4 adds two checks and their cases. The agreement check (rule 9: the prose agrees with the pin) is run on recorded
workflow files from three repositories (fixtures/), with `git ls-remote --tags` served by a fake git from recorded
listings (fixtures/tags), so no case needs the network: the two controls are flagged, ironic main passes, and so do
the planted cases (two pins in one job, version history, regex fixture rows, the repository's own version, a
sentence about another pin) and nova #201's quotation of its old defect; a failed or empty listing exits 2. Its
blocks (agreement-check, step-scope, other-pin, quote-mention, phrase-required, deictic-history, tag-filter,
listing-control) are deleted like the others. The shebang selection (rule 14 in extensionless scripts) refuses a
bare push in an extensionless shell hook; a python shebang, extension or not, is not read, and a mutant that selects
any shebang must refuse those python cases.

1.15.1 changes rule 14's detection from "the words after whitespace or a quote" to the word pair outside comments and
quoted strings, wherever it stands (see the comment block in pinned-uses.yaml). The two lines measured on the org-wide audit of 2026-12-06 are cases (a quoted `die`
message, and a trailing comment whose text holds `;`), with the estate's verbatim push forms and the shell forms
(`bash -c`, `eval`, `$(...)`, backticks) and every wrapper (`xargs`, `parallel`, `flock`, `sudo -u`...). Blocks push-comment, push-trailing-comment,
push-subst-bare, push-subst-quoted, push-shell-c, push-eval and push-yaml-quoted-run each
have a case that flips when the block is deleted. push-self-reference (the chart-push action's own directory, when
CALLER is krateo-platformops/.github) is tested with that caller, the same name in another case, another caller on
the same path (still refused), and a lookalike directory and a script outside the action (still refused).

Run from the repository root: python3 test/pinned-uses/run-cases.py
"""
import os
import re
import subprocess
import sys
import tempfile

import yaml

WORKFLOW = ".github/workflows/pinned-uses.yaml"
STEP = "Every reusable workflow and shared action is pinned by commit SHA with a version comment, no cross-org secrets inherit, no bare chart push"
SHA = "788f1a6c106707ada89792f499afdcf3bc0b5d13"
RW = "krateo-blueprints/charts/.github/workflows/publish-chart.yaml"
CALLER = "krateo-blueprints/example"
# Another organisation's reusable, pinned correctly, so only the inherit check can refuse it.
XORG = "uses: krateo-platformops/.github/.github/workflows/release-notes.yaml@%s # main 2026-11-17" % SHA
# The comment openstack-glance-operator-kog's caller carries above its named secrets, verbatim.
GLANCE_COMMENT = """    # EXPLICIT, NOT `inherit`. `secrets: inherit` carries nothing across an ORGANISATION
    # boundary, and this reusable lives in krateo-platformops while this repo does not. The
    # symptom was silent: HAVE_CRED evaluated false, the job skipped every step and still
    # reported success, so three orgs looked identical and only one was working. Named
    # passing reads this org's own secrets, which is what crosses.
"""
NAMED = """    secrets:
      CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
      RELEASE_FEED_TOKEN: ${{ secrets.RELEASE_FEED_TOKEN }}
"""


def job(uses_line):
    return "on: push\njobs:\n  x:\n    %s\n" % uses_line


def jobs(*bodies):
    # Each body is the job's key lines, already indented by four.
    return "on: push\njobs:\n" + "".join("  j%d:\n%s" % (i, b) for i, b in enumerate(bodies))


# (name, {file: text} or None for no workflows dir, passes?, text the output must contain, block it tests,
#  optionally a dict of extra options: caller, naive)
CASES = [
    ("pinned to a tag's commit", {"a.yaml": job("uses: %s@%s # 1.1.0" % (RW, SHA))}, True, "1 reusable-workflow uses, 0 not pinned", None),
    ("pinned, untagged repo, dated", {"a.yml": job("uses: krateo-platformops/.github/.github/workflows/security.yml@%s # main 2026-11-17" % SHA)}, True, "0 not pinned", None),
    ("quoted target", {"a.yaml": job('uses: "%s@%s" # 1.1.0' % (RW, SHA))}, True, "0 not pinned", None),
    ("local workflow, any ref", {"a.yaml": job("uses: ./.github/workflows/b.yaml")}, True, "0 reusable-workflow uses", None),
    ("action, out of scope", {"a.yaml": "on: push\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v7\n"}, True, "0 reusable-workflow uses", None),
    ("branch ref", {"a.yaml": job("uses: %s@main # 1.1.0" % RW)}, False, "not a 40-hex commit SHA", "sha-check"),
    ("tag ref", {"a.yaml": job("uses: %s@1.1.0 # 1.1.0" % RW)}, False, "not a 40-hex commit SHA", "sha-check"),
    ("abbreviated sha", {"a.yaml": job("uses: %s@788f1a6 # 1.1.0" % RW)}, False, "not a 40-hex commit SHA", "sha-check"),
    ("sha, no comment", {"a.yaml": job("uses: %s@%s" % (RW, SHA))}, False, "needs `# X.Y.Z`", "comment-check"),
    ("sha, comment not a version", {"a.yaml": job("uses: %s@%s # latest" % (RW, SHA))}, False, "needs `# X.Y.Z`", "comment-check"),
    ("one bad among good", {"a.yaml": job("uses: %s@%s # 1.1.0" % (RW, SHA)), "b.yaml": job("uses: %s@main" % RW)}, False, "2 reusable-workflow uses, 1 not pinned", "sha-check"),
    ("no workflow files", None, False, "nothing was checked", None),
    ("cross-org inherit", {"a.yaml": jobs("    %s\n    secrets: inherit\n" % XORG)}, False, "inherit passes nothing across organisations", "inherit-check"),
    # openstack-keystone-operator-kog's caller line before #33, trailing comment and all.
    ("cross-org inherit, commented", {"a.yaml": jobs("    %s\n    permissions:\n      contents: write\n    secrets: inherit  # CLAUDE_CODE_OAUTH_TOKEN, and the optional Slack/feed credentials\n    with:\n      tag: x\n" % XORG)}, False, "a.yaml:7: `secrets: inherit`", "inherit-check"),
    ("cross-org inherit before uses", {"a.yaml": jobs("    secrets: inherit\n    %s\n" % XORG)}, False, "owned by krateo-platformops, not krateo-blueprints", "inherit-check"),
    ("cross-org inherit, quoted", {"a.yaml": jobs("    %s\n    secrets: \"inherit\"\n" % XORG)}, False, "1 cross-org secrets inherit", "inherit-check"),
    ("same-org inherit", {"a.yaml": jobs("    uses: %s@%s # 1.1.0\n    secrets: inherit\n" % (RW, SHA))}, True, "0 cross-org secrets inherit", None),
    ("same-org inherit, owner case", {"a.yaml": jobs("    uses: %s@%s # 1.1.0\n    secrets: inherit\n" % (RW, SHA))}, True, "0 cross-org secrets inherit", None, {"caller": "Krateo-Blueprints/example"}),
    ("cross-org named secrets", {"a.yaml": jobs("    %s\n%s" % (XORG, NAMED))}, True, "0 cross-org secrets inherit", None),
    # The 44-caller false positive: the fixed callers quote the key in the comment that explains the fix.
    ("cross-org, inherit only in comment", {"a.yaml": jobs("    %s\n%s%s" % (XORG, GLANCE_COMMENT, NAMED))}, True, "0 cross-org secrets inherit", None, {"naive": True}),
    ("cross-org, key commented out", {"a.yaml": jobs("    %s\n    # secrets: inherit\n%s" % (XORG, NAMED))}, True, "0 cross-org secrets inherit", None, {"naive": True}),
    # Job scoping: the inherit belongs to a same-org job; the cross-org job passes by name.
    ("inherit in a different job", {"a.yaml": jobs("    %s\n%s" % (XORG, NAMED), "    uses: %s@%s # 1.1.0\n    secrets: inherit\n" % (RW, SHA))}, True, "2 reusable-workflow uses, 0 not pinned (PUBLISHING.md rule 9), 0 floating, 0 cross-org secrets inherit", None, {"naive": True}),
    # A `secrets:` key of a nested mapping is not the job's.
    ("inherit under with:", {"a.yaml": jobs("    %s\n    with:\n      secrets: inherit\n%s" % (XORG, NAMED))}, True, "0 cross-org secrets inherit", None, {"naive": True}),
    ("caller unknown", {"a.yaml": jobs("    %s\n%s" % (XORG, NAMED))}, False, "CALLER (github.repository) is empty", None, {"caller": ""}),
]

# A deliberate float (PUBLISHING.md rule 9): a branch ref with `# floating: YYYY-MM-DD <reason>`.
PF = "krateo-platformops/.github/.github/workflows/release-notes.yaml"
DATE = "2026-11-07"
REASON = "follows the org reusable at main, decided for nova-kog"


def fl(target, ref, comment):
    return job("uses: %s@%s # %s" % (target, ref, comment))


def fl_block(block_lines, comment, blank=False):
    # A job whose `uses:` carries the marker alone, with a comment block above it.
    body = "".join("    # %s\n" % l if l else "    #\n" for l in block_lines)
    return "on: push\njobs:\n  x:\n%s%s    uses: %s@main # %s\n" % (body, "\n" if blank else "", PF, comment)


FORMAT_ERR = "needs `# X.Y.Z`"
CASES += [
    # accepted
    ("float inline reason", {"a.yaml": fl(PF, "main", "floating: %s %s" % (DATE, REASON))}, True,
     "a.yaml:4: %s@main floats since %s, reason: %s" % (PF, DATE, REASON), "float-accept"),
    # The float is a first-class comment form: no format error, and dropping the form is caught as one.
    ("float is no comment-format error", {"a.yaml": fl(PF, "main", "floating: %s %s" % (DATE, REASON))}, True,
     "0 not pinned", "float-form", {"absent": FORMAT_ERR, "mutant_text": FORMAT_ERR}),
    ("float reason in block above", {"a.yaml": fl_block(["NOVA FLOATS THE ORG WORKFLOWS.", "Decided 2026-11-07, reaffirmed 2026-11-18;", "the publisher stays pinned."], "floating: " + DATE)}, True,
     "floats since 2026-11-07, reason: NOVA FLOATS THE ORG WORKFLOWS. Decided 2026-11-07, reaffirmed 2026-11-18; the publisher stays pinned.", "float-accept"),
    ("float non-main branch, blueprints", {"a.yaml": fl("krateo-blueprints/charts/.github/workflows/release-preflight.yaml", "release-2026", "floating: 2026-11-18 staging the next cut")}, True,
     "0 not pinned (PUBLISHING.md rule 9), 1 floating, 0 cross-org secrets inherit", "float-accept"),
    ("float, quoted target", {"a.yaml": job('uses: "krateo-platformops/.github/.github/workflows/security.yml@main" # floating: %s %s' % (DATE, REASON))}, True,
     "1 floating", "float-accept"),
    ("float among pins", {"a.yaml": job("uses: %s@%s # 1.1.0" % (RW, SHA)), "b.yaml": fl(PF, "main", "floating: %s %s" % (DATE, REASON))}, True,
     "2 reusable-workflow uses, 0 not pinned (PUBLISHING.md rule 9), 1 floating, 0 cross-org secrets inherit", None),
    # refused: the date
    ("float, no date", {"a.yaml": fl(PF, "main", "floating: " + REASON)}, False, "where the date belongs", "float-date"),
    ("float, impossible date", {"a.yaml": fl(PF, "main", "floating: 2026-13-45 " + REASON)}, False, "'2026-13-45' where the date belongs", "float-date"),
    ("float, date not ISO", {"a.yaml": fl(PF, "main", "floating: 07/11/2026 " + REASON)}, False, "where the date belongs", "float-date"),
    ("float, marker only", {"a.yaml": fl(PF, "main", "floating:")}, False, "where the date belongs", None),
    # refused: the reason
    ("float, date only, no block", {"a.yaml": fl(PF, "main", "floating: " + DATE)}, False, "floats with no reason", "float-reason"),
    ("float, block of bare #", {"a.yaml": fl_block(["", ""], "floating: " + DATE)}, False, "floats with no reason", "float-reason"),
    ("float, blank line before uses", {"a.yaml": fl_block(["a reason, but detached"], "floating: " + DATE, blank=True)}, False, "floats with no reason", "float-reason"),
    # A comment above the job header belongs to no job.
    ("float, block outside the job", {"a.yaml": "on: push\njobs:\n  # a reason outside the job\n  x:\n    uses: %s@main # floating: %s\n" % (PF, DATE)}, False, "floats with no reason", "float-reason"),
    # refused: what the gate can verify about the target
    ("float, foreign owner", {"a.yaml": fl("octo-org/shared/.github/workflows/x.yaml", "main", "floating: %s %s" % (DATE, REASON))}, False,
     "floats a reusable owned by octo-org", "float-owner"),
    ("float the publisher", {"a.yaml": fl(RW, "main", "floating: %s %s" % (DATE, REASON))}, False, "floats the publisher", "float-publisher"),
    ("float the publisher, case", {"a.yaml": fl("Krateo-Blueprints/charts/.github/workflows/publish-chart.yaml", "main", "floating: %s %s" % (DATE, REASON))}, False,
     "floats the publisher", "float-publisher"),
    ("float on a SHA pin", {"a.yaml": fl(PF, SHA, "floating: %s %s" % (DATE, REASON))}, False, "which is meaningless", "float-sha"),
    ("float a tag", {"a.yaml": fl(PF, "1.1.0", "floating: %s %s" % (DATE, REASON))}, False, "not a branch", "float-branch"),
    ("float a v-tag", {"a.yaml": fl(PF, "v1", "floating: %s %s" % (DATE, REASON))}, False, "not a branch", "float-branch"),
    ("float an abbreviated sha", {"a.yaml": fl(PF, "788f1a6", "floating: %s %s" % (DATE, REASON))}, False, "not a branch", "float-branch"),
    # Not the exemption's syntax: the colon is required.
    ("floating without colon", {"a.yaml": fl(PF, "main", "floating %s %s" % (DATE, REASON))}, False,
     "or a recorded float `# floating: YYYY-MM-DD <reason>`", None),
    # A float does not excuse the cross-org inherit.
    ("float with cross-org inherit", {"a.yaml": jobs("    uses: %s@main # floating: %s %s\n    secrets: inherit\n" % (PF, DATE, REASON))}, False,
     "0 not pinned (PUBLISHING.md rule 9), 1 floating, 1 cross-org secrets inherit", "inherit-check"),
]

# PUBLISHING.md rule 14: the shared chart-push action is pinned like a reusable (`# X.Y.Z`, or `# main YYYY-MM-DD` while
# krateo-platformops/.github is untagged), never floated, and no workflow pushes a chart bare.
ACT = "krateo-platformops/.github/.github/actions/chart-push"


def steps(*lines):
    # A job whose steps are the given lines, each already a full step line without indentation.
    return "on: push\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n" + "".join("      %s\n" % l for l in lines)


def run_block(*body):
    # One step whose `run: |` block holds the given shell lines.
    return steps("- name: release", "  run: |") .replace("  run: |\n", "  run: |\n" + "".join("          %s\n" % l for l in body))


ACT_USE = "- uses: %s@%s # main 2026-11-18" % (ACT, SHA)
PUSH_ERR = "push charts through krateo-platformops/.github/.github/actions/chart-push"
CASES += [
    # the shared action is in scope, pinned like a reusable: dated while its repository is untagged, or a tag
    ("shared action pinned, dated", {"a.yaml": steps(ACT_USE, "  with:", "    chart: dist/demo-0.1.0.tgz")}, True,
     "0 reusable-workflow uses, 0 not pinned (PUBLISHING.md rule 9), 0 floating, 0 cross-org secrets inherit, 1 shared-action uses, 0 bare chart push(es)", None),
    ("shared action pinned, tagged", {"a.yaml": steps("- uses: %s@%s # 1.0.0" % (ACT, SHA))}, True, "1 shared-action uses, 0 bare", None),
    ("shared action, quoted", {"a.yaml": steps('- uses: "%s@%s" # main 2026-11-18' % (ACT, SHA))}, True, "1 shared-action uses", None),
    # release-oci.yaml's call today: refused by the ref and by the missing comment, so neither deletion alone flips it.
    ("shared action at main, as release-oci", {"a.yaml": steps("- uses: %s@main" % ACT)}, False,
     "not a 40-hex commit SHA; the shared chart-push action is always pinned by commit", None),
    ("shared action at main, dated comment", {"a.yaml": steps("- uses: %s@main # main 2026-11-17" % ACT)}, False,
     "not a 40-hex commit SHA; the shared chart-push action is always pinned by commit", "action-sha"),
    ("shared action tag ref", {"a.yaml": steps("- uses: %s@1.0.0 # 1.0.0" % ACT)}, False, "is pinned to '1.0.0'", "action-sha"),
    ("shared action abbreviated sha", {"a.yaml": steps("- uses: %s@f25d6b5 # main 2026-11-17" % ACT)}, False, "1 shared-action uses", "action-scope"),
    ("shared action, owner case", {"a.yaml": steps("- uses: Krateo-Platformops/.GitHub/.github/actions/chart-push@main # main 2026-11-17")}, False,
     "1 not pinned", "action-scope"),
    ("shared action, no comment", {"a.yaml": steps("- uses: %s@%s" % (ACT, SHA))}, False, "the shared chart-push action needs `# X.Y.Z`", "action-comment"),
    ("shared action, comment not a version", {"a.yaml": steps("- uses: %s@%s # latest" % (ACT, SHA))}, False,
     "has comment 'latest'", "action-comment"),
    ("shared action, float on a sha", {"a.yaml": steps("- uses: %s@%s # floating: 2026-11-18 follow main" % (ACT, SHA))}, False,
     "and is never floated", "action-comment"),
    # Refused by both the ref and the comment, so neither deletion alone flips it.
    ("shared action floated", {"a.yaml": steps("- uses: %s@main # floating: 2026-11-18 follow main" % ACT)}, False,
     "never floated (PUBLISHING.md rule 14)", None),
    # Out of scope: another action of the same repository, a name that only starts the same, another owner's.
    ("same repo, another action", {"a.yaml": steps("- uses: krateo-platformops/.github/.github/actions/chart-version-guard@main")}, True,
     "0 shared-action uses", None),
    ("a longer name, out of scope", {"a.yaml": steps("- uses: krateo-platformops/.github/.github/actions/chart-push-extra@main")}, True,
     "0 shared-action uses", None),
    ("another org action, out of scope", {"a.yaml": steps("- uses: krateo-blueprints/actions/.github/actions/chart-push@main")}, True,
     "0 shared-action uses", None),
    # bare pushes
    ("bare helm push, run line", {"a.yaml": steps("- run: helm push dist/demo-0.1.0.tgz oci://ghcr.io/krateo-blueprints/charts")}, False,
     "a.yaml:6: a bare `helm push`; " + PUSH_ERR, "bare-push"),
    ("bare helm push, in a loop", {"a.yaml": run_block("for f in dist/*.tgz; do", '  helm push "$f" oci://ghcr.io/krateo-blueprints/charts', "done")}, False,
     "1 bare chart push(es)", "bare-push"),
    ("bare helm push after &&", {"a.yaml": run_block("helm package charts/demo -d dist && helm push dist/*.tgz oci://ghcr.io/krateo-blueprints/charts")}, False,
     "a bare `helm push`", "bare-push"),
    ("bare helm push, extra spaces", {"a.yaml": run_block("helm  push dist/demo-0.1.0.tgz oci://ghcr.io/krateo-blueprints/charts")}, False,
     "a bare `helm push`", "bare-push"),
    ("bare oras push", {"a.yaml": run_block("oras push ghcr.io/krateo-blueprints/charts/demo:0.1.0 demo-0.1.0.tgz")}, False,
     "a bare `oras push`", "bare-push"),
    ("bare push among clean files", {"a.yaml": steps(ACT_USE), "b.yml": run_block("helm push x.tgz oci://r/p")}, False,
     "1 shared-action uses, 1 bare chart push(es)", "bare-push"),
    # a pinned reusable does not excuse a bare push in the same file
    ("bare push beside a good pin", {"a.yaml": job("uses: %s@%s # 1.1.0" % (RW, SHA)) + "  y:\n    runs-on: ubuntu-latest\n    steps:\n      - run: helm push x.tgz oci://r/p\n"}, False,
     "0 not pinned (PUBLISHING.md rule 9), 0 floating, 0 cross-org secrets inherit, 0 shared-action uses, 1 bare chart push(es)", "bare-push"),
    # commented pushes are not pushes
    ("commented helm push, YAML", {"a.yaml": steps("# - run: helm push dist/demo-0.1.0.tgz oci://ghcr.io/krateo-blueprints/charts", ACT_USE)}, True,
     "0 bare chart push(es)", None),
    ("commented helm push, shell", {"a.yaml": run_block("# was: helm push \"$f\" oci://ghcr.io/krateo-blueprints/charts", "echo done")}, True,
     "0 bare chart push(es)", None),
    ("commented oras push", {"a.yaml": run_block("  # oras push ghcr.io/x/y:1 a.tgz", "true")}, True, "0 bare chart push(es)", None),
    # not a push
    ("helm package and pull", {"a.yaml": run_block("helm package charts/demo -d dist", "helm pull oci://ghcr.io/krateo-blueprints/charts/demo --version 0.1.0")}, True,
     "0 bare chart push(es)", None),
    ("helm-push as part of a word", {"a.yaml": run_block("helm cm-push dist/demo.tgz museum", "echo myhelm push-it", "echo helm pushes")}, True,
     "0 bare chart push(es)", None),
    # Locate mode, as release-oci.yaml and multi-chart loops use it: the pinned action outputs push.sh's path, a loop runs it.
    ("locate mode, then bash \"$path\"", {"a.yaml": steps("- name: Locate the shared chart push", "  id: chart-push", "  uses: %s@%s # main 2026-11-18" % (ACT, SHA),
                                                         "- name: Push every chart", "  env:", "    CHART_PUSH: ${{ steps.chart-push.outputs.path }}", "  run: |",
                                                         "    for tgz in dist/*.tgz; do", '      bash "${CHART_PUSH}" "$tgz" oci://ghcr.io/krateo-blueprints/charts', "    done")}, True,
     "1 shared-action uses, 0 bare chart push(es)", None),
    ("push through the action", {"a.yaml": steps("- name: Push the chart", "  id: push", "  uses: %s@%s # main 2026-11-18" % (ACT, SHA), "  with:", "    chart: dist/demo-0.1.0.tgz", "    repository: oci://ghcr.io/krateo-blueprints/charts")}, True,
     "1 shared-action uses, 0 bare chart push(es)", None),
]

# PUBLISHING.md rule 9 inside shared reusables: a reusable (on: workflow_call) in this repository calling a sibling.
SIB = "krateo-blueprints/charts/.github/workflows/release-preflight.yaml"


def reusable(*job_lines):
    return "on:\n  workflow_call:\njobs:\n  x:\n" + "".join("    %s\n" % l for l in job_lines)


CASES += [
    ("reusable calls a sibling @main", {"publish-chart.yaml": reusable("uses: %s@main # 1.3.0" % SIB)}, False,
     "publish-chart.yaml:5: %s@main is pinned to 'main', not a 40-hex commit SHA" % SIB, "sha-check"),
    ("reusable floats a sibling", {"publish-chart.yaml": reusable("uses: %s@main # floating: 2026-11-18 follow main" % SIB)}, False,
     "floats inside a reusable workflow (on: workflow_call)", "float-reusable"),
    ("reusable floats, reason above", {"publish-chart.yaml": "on:\n  workflow_call:\njobs:\n  x:\n    # follow the sibling\n    uses: %s@main # floating: 2026-11-18\n" % SIB}, False,
     "floats inside a reusable workflow", "float-reusable"),
    ("reusable pins a sibling", {"publish-chart.yaml": reusable("uses: %s@%s # 1.3.0" % (SIB, SHA))}, True,
     "1 reusable-workflow uses, 0 not pinned (PUBLISHING.md rule 9), 0 floating", None),
    ("reusable with chart-push @main", {"publish-chart.yaml": "on:\n  workflow_call:\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: %s@main\n" % ACT}, False,
     "the shared chart-push action is always pinned by commit", None),
    # The same float outside a reusable is still a recorded float (nova-kog's callers): only reusables lose the exemption.
    ("caller floats a sibling", {"lint.yaml": "on: push\njobs:\n  x:\n    uses: %s@main # floating: 2026-11-18 follow main\n" % SIB}, True,
     "1 floating", None),
    ("workflow_call only in a comment", {"lint.yaml": "on: push\n# not on: workflow_call:\njobs:\n  x:\n    uses: %s@main # floating: 2026-11-18 follow main\n" % SIB}, True,
     "1 floating", None),
]

# PUBLISHING.md rule 14 in scripts: a bare push in a *.sh anywhere in the checkout is refused like one in a workflow.
SCRIPT_PUSH = '#!/usr/bin/env bash\nset -euo pipefail\nfor t in dist/*.tgz; do\n  helm push "$t" oci://ghcr.io/krateo-blueprints/charts\ndone\n'
CASES += [
    ("script push (hack/publish-charts.sh)", {"a.yaml": steps(ACT_USE), "hack/publish-charts.sh": SCRIPT_PUSH}, False,
     "hack/publish-charts.sh:4: a bare `helm push` in a script", "script-scan"),
    ("script push, deep in the tree", {"a.yaml": steps(ACT_USE), "charts/tools/bin/release.sh": "oras push ghcr.io/x/y:1 a.tgz\n"}, False,
     "charts/tools/bin/release.sh:1: a bare `oras push` in a script", "script-scan"),
    ("script push inside a retry loop", {"a.yaml": steps(ACT_USE), "hack/push.sh": 'for i in 1 2 3; do\n  if helm push "$1" "$2"; then break; fi\ndone\n'}, False,
     "1 bare chart push(es) (PUBLISHING.md rule 14), 1 script(s) scanned", "script-scan"),
    ("script, commented push", {"a.yaml": steps(ACT_USE), "hack/publish-charts.sh": "# was: helm push \"$t\" oci://r/p\necho ok\n"}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 1 script(s) scanned", None),
    ("script through the action's push.sh", {"a.yaml": steps(ACT_USE), "hack/publish-charts.sh": 'bash "${CHART_PUSH}" "$t" oci://r/p\n'}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 1 script(s) scanned", None),
    ("no scripts at all", {"a.yaml": steps(ACT_USE)}, True, "0 bare chart push(es) (PUBLISHING.md rule 14), 0 script(s) scanned", None),
    # Makefiles are read too (a recipe line may start with `@`); a commented one is not a push.
    ("Makefile push", {"a.yaml": steps(ACT_USE), "Makefile": "publish:\n\t@for c in dist/*.tgz; do helm push $$c oci://r/p; done\n"}, False,
     "Makefile:2: a bare `helm push` in a script", "script-scan"),
    ("Makefile, @helm push", {"a.yaml": steps(ACT_USE), "tools/release.mk": "push:\n\t@helm push dist/x.tgz oci://r/p\n"}, False,
     "tools/release.mk:2: a bare `helm push` in a script", "script-scan"),
    ("Makefile, commented push", {"a.yaml": steps(ACT_USE), "Makefile": "# publish: helm push dist/x.tgz oci://r/p\nall:\n\techo ok\n"}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 1 script(s) scanned", None),
    # A heredoc line is live: it runs.
    ("heredoc in a script", {"a.yaml": steps(ACT_USE), "hack/gen.sh": "cat <<'EOF' > run.sh\nhelm push x.tgz oci://r/p\nEOF\nbash run.sh\n"}, False,
     "hack/gen.sh:2: a bare `helm push` in a script", "script-scan"),
    # Out of scope by design: a .py is not read (a line filter would read docstring prose as code).
    ("a .py docstring naming the command", {"a.yaml": steps(ACT_USE), "hack/gate.py": '"""Refuses a bare\nhelm push in any workflow."""\n'}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 0 script(s) scanned", None),
    ("a .py naming the command", {"a.yaml": steps(ACT_USE), "hack/gate.py": 'assert "helm push" not in text\n'}, True, "0 script(s) scanned", None),
    # krateo-platformops/.github is tagged (1.0.0): a dated pin into it still passes, with a notice.
    ("dated pin into a tagged repo", {"a.yaml": steps(ACT_USE)}, True, "1 dated pin(s) into a tagged repository", None),
    # The notice explains itself: why the dated form exists, what to pin instead, and how to resolve the tag.
    ("dated-pin notice explains the form", {"a.yaml": steps(ACT_USE)}, True,
     "That form is for a publisher with no tags; Dependabot cannot advance such a pin, so it is transitional, and a repository on it is waiting on its publisher to tag. krateo-platformops/.github is tagged from 1.0.0 (charts#23), so pin `# 1.0.0`", None),
    ("dated-pin notice gives ^{}", {"a.yaml": steps(ACT_USE)}, True, "resolve the tag with `^{}`", None),
    ("tagged pin, no notice", {"a.yaml": steps("- uses: %s@%s # 1.0.0" % (ACT, SHA))}, True, "0 dated pin(s) into a tagged repository", None,
     {"absent": "dated pin into a tagged repository::"}),
]


# 1.15.1: a push is the pair `helm push` / `oras push` in code, outside comments and quoted strings (see the rule-14
# comment in pinned-uses.yaml). Lines are given verbatim from the estate; a script carries them (a Makefile for a recipe).
SELF = "krateo-platformops/.github"
CHART_PUSH_SH = ".github/actions/chart-push/push.sh"


def sc(*lines):
    return {"a.yaml": steps(ACT_USE), "hack/p.sh": "\n".join(lines) + "\n"}


def mk(*lines):
    return {"a.yaml": steps(ACT_USE), "Makefile": "publish:\n" + "".join(l + "\n" for l in lines)}


NO_PUSH = "0 bare chart push(es) (PUBLISHING.md rule 14), 1 script(s) scanned"
ONE_PUSH = "1 bare chart push(es) (PUBLISHING.md rule 14), 1 script(s) scanned"
CASES += [
    # not a push: text inside a quoted argument, or a trailing comment, runs nothing
    ("quoted die message (measured)", sc('[ -n "$orphan" ] || die "helm push ${tgz} failed, and not with GHCR\'s tag read-after-write race; not retrying"'), True, NO_PUSH, None),
    ("trailing comment with ; (measured)", sc('tag="${version//+/_}" # OCI tags cannot hold "+"; helm push writes it as "_"'), True, NO_PUSH, "push-trailing-comment"),
    ("echo message", sc('echo "helm push failed:"'), True, NO_PUSH, None),
    ("printf message", sc("printf 'oras push %s\\n' x"), True, NO_PUSH, None),
    ("assignment, trailing comment", sc("x=1 # helm push later"), True, NO_PUSH, None),
    ("die message, the second push", sc('die "the second push of ${tgz} failed"'), True, NO_PUSH, None),
    ("comment line holding a command list", sc("# build; helm push x y"), True, NO_PUSH, "push-comment"),
    ("YAML comment item holding a command list", {"a.yaml": steps("- # build; helm push x y", "- run: true")}, True, "0 bare chart push(es)", None),
    ("# inside ${x#y}, $# and a#b is no comment, so the push after them is seen", sc('echo ${x#y} $# a#b; helm push a b'), False, ONE_PUSH, None),
    ("-c script that is a comment", sc("bash -c '# helm push a b'"), True, NO_PUSH, None),
    ("pair as a quoted argument", sc("git log --grep 'helm push'"), True, NO_PUSH, None),
    ("a quoted YAML value that names the command", {"a.yaml": steps('- name: "helm push the chart, oras push too"', "  run: echo ok")}, True, "0 bare chart push(es)", None),
    # accepted consequence: UNQUOTED prose naming the pair is a finding (fails toward flagging); the fix is to quote it
    ("unquoted echo of the pair is a finding", sc("echo helm push"), False, ONE_PUSH, None),
    ("unquoted YAML name naming the pair is a finding", {"a.yaml": steps("- name: helm push the chart", "  run: echo ok")}, False, "a.yaml:6: a bare `helm push`", None),
    ("pair after a script name is a finding", sc("bash release.sh helm push a"), False, ONE_PUSH, None),
    # a push: verbatim forms from the estate
    ("if helm push, redirected", sc('if helm push "$tgz" "$repo" >"$work/first" 2>&1; then'), False, ONE_PUSH, None),
    ("helm push || { ...; die }", sc('helm push "$tgz" "$repo" >"$work/second" 2>&1 || { cat "$work/second" >&2; die "x"; }'), False, ONE_PUSH, None),
    ("push beside an echo of its own failure", sc('  helm push "$1" "$2" >"$tmp/push.out" 2>&1 || { echo "helm push failed:"; cat "$tmp/push.out"; exit 1; }'), False, ONE_PUSH, None),
    ("run: helm push | tee", {"a.yaml": steps("- name: p", '  run: helm push "$RUNNER_TEMP/pkg/a.tgz" "$REGISTRY_NS" | tee "$RUNNER_TEMP/push.out"')}, False, "1 bare chart push(es)", "bare-push"),
    ("push, then || push with $(ls | head)", sc('            helm push dist/*-crd-*.tgz "${OCI_REPO}" 2>/dev/null || helm push "$(ls dist/*.tgz | head -1)" "${OCI_REPO}"'), False, ONE_PUSH, None),
    ("Makefile recipe, tab", mk("\thelm push ./$(HELM_DIST_FOLDER)/kagent-$(VERSION).tgz $(HELM_REPO)/kagent/helm"), False, "Makefile:2: a bare `helm push` in a script", None),
    ("Makefile recipe, @", mk("\t@helm push x y"), False, "Makefile:2: a bare `helm push` in a script", None),
    ("Makefile recipe, -@ prefixes", mk("\t-@helm push x y"), False, "Makefile:2: a bare `helm push` in a script", None),
    ("oras push, line continued, .tgz on the next line", sc("          oras push \\", "            ghcr.io/x/charts/foo:1.0.0 \\", "            foo-1.0.0.tgz"), False, "hack/p.sh:1: a bare `oras push` in a script", None),
    ("oras push, Helm media type on the continuation line", sc("oras push ghcr.io/x/charts/foo:1.0.0 \\", "  --config cfg.json:application/vnd.cncf.helm.config.v1+json \\", "  chart-data"), False, "hack/p.sh:1: a bare `oras push` in a script", None),
    ("oras push of a chart, one line", sc("oras push ghcr.io/x/charts/foo:1.0.0 foo-1.0.0.tgz"), False, "a bare `oras push` in a script", None),
    ("oras push of a non-chart artifact (verbatim, run block)", {"a.yaml": steps("- name: Publish the graph", "  run: |", "    oras push \\", "      --artifact-type application/vnd.krateo.graph.v1 \\", '      "${REF}:${DATE}" \\', "      krateo-graph.db:application/vnd.krateo.graph.sqlite3")}, True, "0 bare chart push(es)", "push-oras-chart-only"),
    ("oras push, variable file (doubt is a finding)", sc('oras push ghcr.io/x/y:1 "$CHART"'), False, "hack/p.sh:1: a bare `oras push` in a script", None),
    ("oras push, .tgz with an explicit non-Helm type", sc("oras push ghcr.io/x/y:1 chart.tgz:application/vnd.oci.image.layer.v1.tar"), False, "a bare `oras push` in a script", None),
    ("oras push, --artifact-type is the Helm config type", sc("oras push --artifact-type application/vnd.cncf.helm.config.v1+json ghcr.io/x/y:1 data:application/x-data"), False, "a bare `oras push` in a script", None),
    ("oras push, some file without a media type", sc("oras push ghcr.io/x/y:1 a.db:application/x-db b.db"), False, "a bare `oras push` in a script", None),
    ("oras push, explicit non-Helm types, one line", sc("oras push ghcr.io/x/y:1 a.db:application/x-db b.json:application/json"), True, NO_PUSH, "push-oras-chart-only"),
    ("oras push, --artifact-type non-Helm, variable file", sc('oras push --artifact-type application/vnd.example.sbom.v1 ghcr.io/x/y:1 "$FILE"'), True, NO_PUSH, "push-oras-chart-only"),
    # the deciding token is only on a continuation line: with the joining deleted this passes
    ("oras push, Helm config only on a continuation line", sc("oras push ghcr.io/x/y:1 data.db:application/x-db \\", "  --config cfg.json:application/vnd.cncf.helm.config.v1+json"), False, "hack/p.sh:1: a bare `oras push` in a script", "push-oras-continuation"),
    ("oras push, .tgz only on a continuation line", sc("oras push --artifact-type application/x-data ghcr.io/x/y:1 \\", "  foo-1.0.0.tgz"), False, "hack/p.sh:1: a bare `oras push` in a script", "push-oras-continuation"),
    ("helm push is always a chart push, even with a .db argument", sc("helm push krateo-graph.db oci://r/p"), False, "a bare `helm push` in a script", None),
    ("push in a bash -c string", sc('bash -c "helm push a b"'), False, "a bare `helm push` in a script", "push-shell-c"),
    ("push in a sh -ec string", sc("sh -ec 'helm push a b'"), False, "a bare `helm push` in a script", "push-shell-c"),
    ("push in an eval string", sc('eval "helm push a b"'), False, "a bare `helm push` in a script", "push-eval"),
    ("push in a quoted $()", sc('echo "$(helm push a b)"'), False, "a bare `helm push` in a script", "push-subst-quoted"),
    ("push in a backtick substitution", sc("x=`helm push a b`"), False, "a bare `helm push` in a script", "push-subst-bare"),
    ("push in an unquoted $()", sc("x=$(helm push a b)"), False, "a bare `helm push` in a script", None),
    ("push after a VAR=value", sc("FOO=1 helm push a b"), False, "a bare `helm push` in a script", None),
    ("push after sudo", sc("sudo helm push a b"), False, "a bare `helm push` in a script", None),
    ("push after sudo -E env VAR=1", sc("sudo -E env A=1 helm push a b"), False, "a bare `helm push` in a script", None),
    ("push in a subshell", sc("(cd d && helm push a b)"), False, "a bare `helm push` in a script", None),
    ("push after then", sc("if x; then helm push a b; fi"), False, "a bare `helm push` in a script", None),
    ("push in a YAML-quoted run", {"a.yaml": steps("- name: p", '  run: "helm push a b"')}, False, "1 bare chart push(es)", "push-yaml-quoted-run"),
    ("push in a zsh -lc string", sc('zsh -lc "echo hi; helm push a"'), False, "a bare `helm push` in a script", "push-shell-c"),
    # No loosening: every real invocation the old regex caught is still caught.
    ("xargs -n1 helm push", sc("xargs -n1 helm push"), False, "a bare `helm push` in a script", None),
    ("xargs with an option argument", sc("ls dist/*.tgz | xargs -I {} -P 4 helm push {} oci://x"), False, "a bare `helm push` in a script", None),
    ("find -exec helm push", sc("find dist -name '*.tgz' -exec helm push {} oci://x \\;"), False, "a bare `helm push` in a script", None),
    ("find -execdir oras push", sc("find . -name '*.tgz' -execdir oras push r:1 {} +"), False, "a bare `oras push` in a script", None),
    ("sudo -u root helm push", sc("sudo -u root helm push a b"), False, "a bare `helm push` in a script", None),
    ("sudo -Eg staff helm push", sc("sudo -Eg staff helm push a b"), False, "a bare `helm push` in a script", None),
    ("sudo --user root helm push", sc("sudo --user root helm push a b"), False, "a bare `helm push` in a script", None),
    ("sudo -h host helm push (ambiguous option)", sc("sudo -h host helm push a b"), False, "a bare `helm push` in a script", None),
    ("sudo -h helm push (ambiguous option, no host)", sc("sudo -h helm push a b"), False, "a bare `helm push` in a script", None),
    ("sudo with an unknown option", sc("sudo --made-up-flag helm push a b"), False, "a bare `helm push` in a script", None),
    ("nice -n 10 helm push", sc("nice -n 10 helm push a b"), False, "a bare `helm push` in a script", None),
    ("nice -10 helm push", sc("nice -10 helm push a b"), False, "a bare `helm push` in a script", None),
    ("timeout 300 helm push", sc("timeout 300 helm push a b"), False, "a bare `helm push` in a script", None),
    ("timeout -s KILL 300 helm push", sc("timeout -s KILL 300 helm push a b"), False, "a bare `helm push` in a script", None),
    ("env -i PATH=\"$PATH\" helm push", sc('env -i PATH="$PATH" helm push a b'), False, "a bare `helm push` in a script", None),
    ("env -u NAME helm push", sc("env -u HTTP_PROXY helm push a b"), False, "a bare `helm push` in a script", None),
    ("nohup helm push", sc("nohup helm push a b"), False, "a bare `helm push` in a script", None),
    ("stdbuf -oL helm push", sc("stdbuf -oL helm push a b"), False, "a bare `helm push` in a script", None),
    ("stdbuf -o L helm push", sc("stdbuf -o L helm push a b"), False, "a bare `helm push` in a script", None),
    ("nested prefix commands", sc("sudo -u root nohup nice -n 5 timeout 60 xargs -n1 helm push"), False, "a bare `helm push` in a script", None),
    ("prefix command, then another command, still the pair", sc("sudo -u root ls helm push"), False, ONE_PUSH, None),
    ("xargs echo of the pair, still the pair", sc("xargs -n1 echo helm push"), False, ONE_PUSH, None),
    # position does not matter: every wrapper is covered
    ("parallel helm push", sc("parallel helm push ::: a.tgz"), False, "a bare `helm push` in a script", None),
    ("watch helm push", sc("watch helm push a b"), False, "a bare `helm push` in a script", None),
    ("flock helm push", sc("flock /tmp/l helm push a b"), False, "a bare `helm push` in a script", None),
    ("ionice helm push", sc("ionice -c3 helm push a b"), False, "a bare `helm push` in a script", None),
    ("chronic helm push", sc("chronic helm push a b"), False, "a bare `helm push` in a script", None),
    ("find -exec of another command", sc("find . -exec ls {} \\; # helm push"), True, NO_PUSH, None),
    # Self-reference: the chart-push action's own scripts are no findings in its own repository, by github.repository.
    ("action's own push.sh, in its own repository", {"a.yaml": steps(ACT_USE), CHART_PUSH_SH: 'helm push "$1" "$2"\n'}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 0 script(s) scanned (and 1 in the chart-push action's own directory, exempt)", "push-self-reference", {"caller": SELF}),
    ("action's own push.sh, repository in another case", {"a.yaml": steps(ACT_USE), CHART_PUSH_SH: 'helm push "$1" "$2"\n'}, True,
     "0 script(s) scanned (and 1 in the chart-push action's own directory, exempt)", "push-self-reference", {"caller": "Krateo-Platformops/.GitHub"}),
    ("same path, another repository", {"a.yaml": steps(ACT_USE), CHART_PUSH_SH: 'helm push "$1" "$2"\n'}, False,
     ".github/actions/chart-push/push.sh:1: a bare `helm push` in a script", None),
    ("own repository, a script outside the action", {"a.yaml": steps(ACT_USE), "hack/p.sh": 'helm push "$1" "$2"\n'}, False, ONE_PUSH, None, {"caller": SELF}),
    ("own repository, a lookalike directory", {"a.yaml": steps(ACT_USE), ".github/actions/chart-push-extra/push.sh": 'helm push "$1" "$2"\n'}, False,
     ".github/actions/chart-push-extra/push.sh:1: a bare `helm push`", None, {"caller": SELF}),
    ("own repository, a workflow with a bare push", {"a.yaml": steps(ACT_USE, "- run: helm push x y")}, False, "a.yaml:7: a bare `helm push`", None, {"caller": SELF}),
]


# Rule 9, the prose agrees with the pin (1.4.4). Recorded inputs: three repositories' workflow files at the commits
# named, and `git ls-remote --tags` listings served by a fake git (fixtures/tags), so the cases need no network.
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    d = os.path.join(FIX, name)
    return {f: open(os.path.join(d, f)).read() for f in sorted(os.listdir(d))}


P = "0123456789abcdef0123456789abcdef01234567"
PUB = "krateo-blueprints/charts/.github/workflows/publish-chart.yaml"
AGREE_OK = "0 pin comment(s) disagreeing with the pin"
TWO_PINS = """on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      # Pinned to v7.0.1, the release that fixed the credential persistence default.
      - uses: actions/checkout@%s # v7.0.1
      # Pinned to v5.0.0, verified here with git ls-remote.
      - uses: azure/setup-helm@%s # v5.0.0
        with:
          version: v3.19.0
""" % (P, P)
HISTORY = """on: push
jobs:
  # 1.0.1 lost a race on the gh-pages push, 1.0.3 <- pinned here.
  publish:
    uses: %s@%s # 1.0.3
""" % (PUB, P)
FIXTURE_ROWS = """on: push
jobs:
  # A regex fixture inside the pin's own block. VERIFIED BY EXECUTING THIS LINE, extracted and run verbatim:
  #
  #   0.1.9 1.0.0 10.20.30                     ACCEPTED
  #   01.1.0 0.2.0-rc1 v0.1.9 0.1              REFUSED
  publish:
    uses: %s@%s # 1.4.2
""" % (PUB, P)
OWN_VERSION = """on: push
jobs:
  # Verified here: this chart publishes 0.1.9 through it.
  publish:
    uses: %s@%s # 1.4.2
""" % (PUB, P)
OTHER_PIN = """on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      # setup-helm is pinned to v5.0.0 in the next step.
      - uses: actions/checkout@%s # v7.0.1
      - uses: azure/setup-helm@%s # v5.0.0
""" % (P, P)
STALE = """on: push
jobs:
  # Pinned to the commit tag 1.0.2 points at.
  publish:
    uses: %s@%s # 1.4.2
""" % (PUB, P)
CHART_PUSH = "krateo-platformops/.github/.github/actions/chart-push"


def referent_case(comment_lines, version):
    # One step pinning the shared chart-push action (krateo-platformops/.github, whose only tag is 1.0.0), with the
    # given comment block above it.
    body = "".join("      # %s\n" % l if l else "      #\n" for l in comment_lines)
    return "on: push\njobs:\n  release:\n    runs-on: ubuntu-latest\n    steps:\n%s      - uses: %s@%s # %s\n" % (body, CHART_PUSH, P, version)


CHARTS_TABLE = ["The publisher's history, from krateo-blueprints/charts:", "  1.0.2  retries that race",
                "  1.0.3  case-insensitive repository names   <- pinned here"]
CASES += [
    # The numbers belong to the repository named before them (openstack-nova-operator-kog's table of charts versions).
    ("charts table over a platformops pin", {"a.yaml": referent_case(CHARTS_TABLE, "1.0.3")}, False,
     "a.yaml:8: names 1.0.3 of krateo-blueprints/charts, but the pin at .github/workflows/a.yaml:9 is krateo-platformops/.github `# 1.0.3`, another repository", "referent"),
    # The same number in both repositories: platformops 1.0.0 exists, but the comment names charts 1.0.0.
    ("charts 1.0.0 over a platformops 1.0.0", {"a.yaml": referent_case(["Verified here against krateo-blueprints/charts: its tag 1.0.0 peels to this commit."], "1.0.0")}, False,
     "names 1.0.0 of krateo-blueprints/charts, but the pin at .github/workflows/a.yaml:7 is krateo-platformops/.github `# 1.0.0`, another repository", "referent"),
    ("platformops history over a platformops pin", {"a.yaml": referent_case(["Resolved from https://github.com/krateo-platformops/.github:", "1.0.0 <- pinned here"], "1.0.0")}, True,
     AGREE_OK, None),
    # ironic's chart-push block opens with "krateo-blueprints/charts PUBLISHING.md rule 14", but its `# 1.0.0` sentence
    # names krateo-platformops/.github: the block's first line does not own a later sentence.
    ("a block's opening repository", {"a.yaml": referent_case(["krateo-blueprints/charts PUBLISHING.md rule 14: charts go through this action.", "",
                                                                "`# 1.0.0` since 2026-11-18: this pin follows krateo-platformops/.github's tags."], "1.0.0")}, True,
     AGREE_OK, None),
    ("a file path is not a repository", {"a.yaml": referent_case(["krateo-blueprints/index.yaml lists 1.0.0; this pin is 1.0.0 of the action."], "1.0.0")}, True,
     AGREE_OK, None),
]
CASES += [
    ("aruba before #99 (control)", fixture("aruba-dad81ec"), False,
     ".github/workflows/release-tag.yaml:257: names 1.0.2 of krateo-blueprints/charts, but the pin at .github/workflows/release-tag.yaml:290 is `# 1.4.2` (job scope, lines 250-296; 15 distinct tags of krateo-blueprints/charts listed, 12 of them annotated)",
     "agreement-check"),
    ("nova before #197 (control)", fixture("nova-558ee7e"), False,
     ".github/workflows/lint.yaml:57: names 1.3.0 of krateo-blueprints/charts, but the pin at .github/workflows/lint.yaml:67 is `# 1.4.2` (job scope, lines 48-67;",
     "agreement-check"),
    ("ironic main 02ff492 passes", fixture("ironic-02ff492"), True, AGREE_OK, "phrase-required"),
    ("ironic main 02ff492, its history sentence", fixture("ironic-02ff492"), True, AGREE_OK, "deictic-history"),
    # A past-tense claim is read as history and is not verified: this one is false (the pin never sat at 1.0.2), and it
    # passes. That is a stated limit (PUBLISHING.md rule 9), recorded here so a change to it is a decision.
    ("known limit: false history in the past tense", {"a.yaml": STALE.replace("Pinned to the commit tag 1.0.2 points at.", "This pin was moved to 1.0.2 in #12.").replace("# 1.4.2", "# 1.4.3")}, True,
     AGREE_OK, "deictic-history"),
    ("'this pin is' over a newer pin", {"a.yaml": STALE.replace("Pinned to the commit tag 1.0.2 points at.", "This pin is the commit 1.0.2 carries.")}, False,
     "a.yaml:3: names 1.0.2 of krateo-blueprints/charts", "agreement-check"),
    ("two pins in one job", {"a.yaml": TWO_PINS}, True, AGREE_OK, "step-scope"),
    ("version history agrees", {"a.yaml": HISTORY}, True, AGREE_OK, None),
    ("regex fixture rows", {"a.yaml": FIXTURE_ROWS}, True, AGREE_OK, "phrase-required"),
    ("the repo's own version", {"a.yaml": OWN_VERSION}, True, AGREE_OK, "tag-filter"),
    ("nova #201 quotes its old defect", fixture("nova-955b926"), True, AGREE_OK, "quote-mention"),
    ("a sentence about another pin", {"a.yaml": OTHER_PIN}, True, AGREE_OK, "other-pin"),
    ("stale 'pinned to' over a newer pin", {"a.yaml": STALE}, False,
     "a.yaml:3: names 1.0.2 of krateo-blueprints/charts, but the pin at .github/workflows/a.yaml:5 is `# 1.4.2`", "agreement-check"),
    ("tag listing fails", {"a.yaml": STALE}, False, "is not known; this is a failed measurement, not a pass (exit 2)",
     "listing-control", {"git": "fail", "exit": 2}),
    ("tag listing empty", {"a.yaml": STALE}, False, "listed no tags, so whether a comment names a tag", "listing-control",
     {"git": "empty", "exit": 2}),
    ("no listing needed", {"a.yaml": job("uses: %s@%s # 1.4.2" % (PUB, P))}, True, "0 tag listing(s) (none needed), 0 failed", None,
     {"git": "fail"}),
]

# Rule 14 in an extensionless shell script (1.4.4): selected by its shebang, not its name. A python shebang is not shell.
HOOK = "#!/usr/bin/env bash\nset -euo pipefail\nhelm push \"dist/x-$1.tgz\" oci://ghcr.io/krateo-blueprints/charts\n"
# The prose starts a line with the command, so a mutant that reads it as shell (any shebang) must refuse it.
PY_MSG = '#!/usr/bin/env python3\n"""\nhelm push is refused in CI; use chart-push\n"""\n'
IRONIC_PY = open(os.path.join(FIX, "ironic-scripts", "check-chart-version-moved.py")).read()
CASES += [
    ("extensionless hook with a bare push", {"a.yaml": steps(ACT_USE), "hack/release-preflight": HOOK}, False,
     "hack/release-preflight:3: a bare `helm push` in a script", "shebang-select"),
    ("extensionless #!/bin/sh push", {"a.yaml": steps(ACT_USE), "bin/release": "#!/bin/sh\noras push ghcr.io/x/y:1 a.tgz\n"}, False,
     "bin/release:2: a bare `oras push` in a script", "shebang-select"),
    ("extensionless python naming the command", {"a.yaml": steps(ACT_USE), "scripts/check-version": PY_MSG}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 0 script(s) scanned", None, {"shebang_naive": True}),
    ("ironic's check-chart-version-moved.py", {"a.yaml": steps(ACT_USE), "scripts/check-chart-version-moved.py": IRONIC_PY}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 0 script(s) scanned", None, {"shebang_naive": True}),
    ("the same file without its extension", {"a.yaml": steps(ACT_USE), "scripts/check-chart-version-moved": IRONIC_PY}, True,
     "0 bare chart push(es) (PUBLISHING.md rule 14), 0 script(s) scanned", None, {"shebang_naive": True}),
]

NAIVE_BODY = """owner = target.split("/", 1)[0].lower()
if owner != caller_owner and "secrets: inherit" in "\\n".join(lines):
    inherits.append("%s: naive text search found secrets: inherit" % where)"""


def step_script():
    wf = yaml.safe_load(open(WORKFLOW))
    steps = wf["jobs"]["pinned-uses"]["steps"]
    matches = [s for s in steps if s.get("name") == STEP]
    if len(matches) != 1:
        sys.exit("FAIL: expected exactly one step named %r in %s, found %d" % (STEP, WORKFLOW, len(matches)))
    return matches[0]["run"]


def without(script, block):
    lines = script.split("\n")
    b = [i for i, l in enumerate(lines) if "# BEGIN %s" % block in l]
    e = [i for i, l in enumerate(lines) if "# END %s" % block in l]
    if len(b) != 1 or len(e) != 1 or b[0] >= e[0]:
        sys.exit("FAIL: block %r is not marked exactly once in the step; the mutation cannot be made" % block)
    return "\n".join(lines[:b[0]] + lines[e[0] + 1:])


def replaced(script, block, body):
    lines = script.split("\n")
    b = [i for i, l in enumerate(lines) if "# BEGIN %s" % block in l]
    e = [i for i, l in enumerate(lines) if "# END %s" % block in l]
    if len(b) != 1 or len(e) != 1 or b[0] >= e[0]:
        sys.exit("FAIL: block %r is not marked exactly once in the step; the mutation cannot be made" % block)
    pad = lines[b[0]][:len(lines[b[0]]) - len(lines[b[0]].lstrip(" "))]
    return "\n".join(lines[:b[0]] + [pad + l for l in body.split("\n")] + lines[e[0] + 1:])


def opts(case):
    return case[5] if len(case) > 5 else {}


FAKE_GIT = r"""#!/usr/bin/env bash
# Serves recorded `git ls-remote --tags` listings (fixtures/tags) to the step, so its cases need no network.
if [ "${1:-}" = ls-remote ] && [ "${2:-}" = --tags ]; then
  case "${FAKE_GIT_MODE:-}" in
    fail) echo "fatal: unable to access '$3': Could not resolve host: github.com" >&2; exit 128 ;;
    empty) exit 0 ;;
  esac
  repo="${3#https://github.com/}"
  f="${TAGS_DIR}/${repo//\//__}.txt"
  [ -f "$f" ] || { echo "fatal: repository '$3' not found" >&2; exit 128; }
  grep -v '^#' "$f"
  exit 0
fi
echo "fake git: only ls-remote --tags is served" >&2
exit 2
"""


def run(script, files, caller=CALLER, git=""):
    return run_rc(script, files, caller, git)[:2]


def run_rc(script, files, caller=CALLER, git=""):
    with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as bindir:
        open(os.path.join(bindir, "git"), "w").write(FAKE_GIT)
        os.chmod(os.path.join(bindir, "git"), 0o755)
        if files is not None:
            wf = os.path.join(repo, ".github", "workflows")
            os.makedirs(wf)
            for name, text in files.items():
                # A name with a slash is a path from the repository root (a script); a bare name is a workflow.
                p = os.path.join(repo, name) if "/" in name else os.path.join(wf, name)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w").write(text)
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
            f.write(script)
        env = dict(os.environ, WORKDIR=repo, CALLER=caller, PATH=bindir + os.pathsep + os.environ["PATH"],
                   TAGS_DIR=os.path.join(FIX, "tags"), FAKE_GIT_MODE=git)
        p = subprocess.run(["bash", f.name], env=env, capture_output=True, text=True)
        os.unlink(f.name)
        return p.returncode == 0, p.stdout + p.stderr, p.returncode


def main():
    script = step_script()
    failures = 0
    for case in CASES:
        name, files, want_ok, want_text = case[:4]
        ok, out, rc = run_rc(script, files, opts(case).get("caller", CALLER), opts(case).get("git", ""))
        absent = opts(case).get("absent")
        good = ok == want_ok and want_text in out and not (absent and absent in out)
        if "exit" in opts(case):
            good = good and rc == opts(case)["exit"]
        failures += not good
        print("%s  %-30s exit=%d  (want %s, %r)" % ("ok  " if good else "FAIL", name, rc,
                                                     ("exit %d" % opts(case)["exit"]) if "exit" in opts(case) else
                                                     "success" if want_ok else "failure", want_text))
        if not good:
            print("      output: " + out.strip().replace("\n", "\n              "))
    blocks = ("sha-check", "comment-check", "float-form", "inherit-check", "float-accept",
              "float-date", "float-reason", "float-owner", "float-publisher", "float-sha", "float-branch",
              "action-scope", "action-sha", "action-comment", "bare-push", "push-comment", "float-reusable",
              "script-scan", "shebang-select", "agreement-check", "step-scope", "other-pin", "quote-mention",
              "phrase-required", "deictic-history", "tag-filter", "listing-control", "referent",
              "push-trailing-comment", "push-subst-bare", "push-subst-quoted", "push-shell-c", "push-eval",
              "push-yaml-quoted-run", "push-self-reference", "push-oras-chart-only",
              "push-oras-continuation")
    for block in blocks:
        mutant = without(script, block)
        for case in CASES:
            name, files, want_ok, _, tests = case[:5]
            if tests != block or name == "one bad among good":
                continue
            ok, out = run(mutant, files, opts(case).get("caller", CALLER), opts(case).get("git", ""))
            why = opts(case).get("mutant_text")
            good = ok != want_ok and (not why or why in out)
            failures += not good
            print("%s  without %-15s %-30s %s" % ("ok  " if good else "FAIL", block, name,
                                                  "verdict flips, so the case tests this block" if good else
                                                  "VERDICT UNCHANGED: the case does not test this block"))
    # Every block is tested by at least one case: a block no case names is checked by nothing.
    for block in blocks:
        if not any(len(c) > 4 and c[4] == block for c in CASES):
            failures += 1
            print("FAIL  block %s has no case that tests it" % block)
    naive = replaced(script, "inherit-check", NAIVE_BODY)
    for case in CASES:
        if not opts(case).get("naive"):
            continue
        ok, out = run(naive, case[1], opts(case).get("caller", CALLER))
        good = not ok and "naive text search" in out
        failures += not good
        print("%s  naive search  %-30s %s" % ("ok  " if good else "FAIL", case[0],
                                              "refused, so the case tells the key from a mention" if good else
                                              "NOT REFUSED: the case does not exercise the difference"))
    # Selecting every shebang would read a python file as shell: the python cases must be refused by that mutant,
    # so they are shown to test the shell match rather than pass for lack of anything to read.
    pattern = 'SHELL_SHEBANG = re.compile(r"^#!.*\\b(ba|da|k|z)?sh\\b")'
    if script.count(pattern) != 1:
        sys.exit("FAIL: the shebang pattern is not in the step exactly once; the mutation cannot be made")
    any_shebang = script.replace(pattern, 'SHELL_SHEBANG = re.compile(r"^#!")')
    for case in CASES:
        if not opts(case).get("shebang_naive"):
            continue
        ok, out = run(any_shebang, case[1], opts(case).get("caller", CALLER))
        good = not ok and "a bare `helm push` in a script" in out
        failures += not good
        print("%s  any shebang  %-30s %s" % ("ok  " if good else "FAIL", case[0],
                                             "refused, so the case tests the shell match" if good else
                                             "NOT REFUSED: the case does not exercise the shell match"))
    print("%d case(s) and their mutants, %d failure(s)" % (len(CASES), failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
