#!/usr/bin/env python3
"""Self-test for the reusable repository-standard.yaml.

Runs the workflow's OWN check (the `python3 -I - <<'PY'` heredoc, extracted from the file) against
generated repository trees:
  - a repository that conforms passes;
  - each case breaks exactly one rule and must fail with that rule's id, and only that one; a case for an
    advisory rule (REPOSITORY.md: R8's reference check, R9) must pass and warn with that rule's id;
  - a Chart.yaml under a test fixture or a vendored subchart (chart/charts/<x>/) is not a chart of the
    repository, so it must not trip R2; a top-level charts/<name>/ IS one, in the wrong place, and must;
  - R9 reads a response file (REPO_API) the cases write: an absent security_and_analysis field is one
    notice and never a pass, and a repository that does not publish gets nothing;
  - R10 and R5's index_channel read the callee of every remote `uses:` AT THE COMMIT it pins, through the
    GitHub API; the cases point GITHUB_API_URL at a local fake that serves the commits and contents
    endpoints, so the real fetch path runs. The fake serves release-oci at its real 1.0.1, 1.1.0 and
    2.0.0 input sets (index_channel is declared, and required, only from 2.0.0);
  - then every marked rule block (`# [rule:Rn]` ... `# [/rule:Rn]`) is deleted in turn, and each case
    that block exists for must flip to passing. Every rule has at least one case.
Exit 0 only if every expectation holds.
"""
import base64, http.server, json, os, re, shutil, subprocess, sys, tempfile, textwrap, threading, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
WF = os.path.join(HERE, "..", "..", ".github", "workflows", "repository-standard.yaml")
NAME = "acme-provider-kog"

USES = {
    "release": ["krateo-platformops/.github/.github/workflows/release-oci.yaml"],
    "lint": [
        "krateo-blueprints/charts/.github/workflows/pinned-uses.yaml",
        "krateo-platformops/.github/.github/workflows/lint-docs.yaml",
    ],
    "security": ["krateo-platformops/.github/.github/workflows/security.yml"],
    "notes": ["krateo-platformops/.github/.github/workflows/release-notes.yaml"],
}
SHA = "0" * 40
DOCS = ["index.md", "overview.md", "configuration.md", "usage.md", "api.md", "examples.md", "log.md",
        "release.md", "llms.txt"]


RO = USES["release"][0]
RO_REPO, RO_FILE = "krateo-platformops/.github", ".github/workflows/release-oci.yaml"
C101, C110, C200, C210 = "1" * 40, "3" * 40, "4" * 40, "5" * 40
C380 = "6" * 40  # a release-oci 3.8.0-shaped callee (the real one is b963a32a7dc9)
C351 = "5da099340d33853b376b04f97f31dc27730fac41"  # release-oci 3.5.1, the pin of oasgen-provider's own caller
PROBE_COMMIT = "7da11cb60cee5cbfc7d9e8c9328692807b43cefd"


def callee(**inputs):
    """A callee's workflow text; each keyword is an input, its value the spec lines (`required: true`...)."""
    out = "on:\n  workflow_call:\n"
    if inputs:
        out += "    inputs:\n"
        for name, spec in inputs.items():
            out += f"      {name}:\n" + "".join(f"        {k}: {v}\n" for k, v in spec.items())
    return out + "jobs:\n  x:\n    runs-on: ubuntu-latest\n"


OPT = {"required": "false", "default": "x", "type": "string"}
# release-oci's real input sets (read from krateo-platformops/.github at 1.0.1, 1.1.0 and 2.0.0).
V101 = callee(chart_version=OPT, app_version=OPT, oci_repo=OPT, chart_root=OPT)
V110 = callee(chart_version=OPT, app_version=OPT, oci_repo=OPT, chart_root=OPT, dry_run=OPT, preflight_working_directory=OPT)
V200 = callee(chart_version=OPT, app_version=OPT, oci_repo=OPT, chart_root=OPT, dry_run=OPT,
              index_channel={"required": "true", "type": "string"}, preflight_working_directory=OPT)
# release-oci declares its token as an optional secret (required only in the steps, for a channel other than none).
V200 = V200.replace("jobs:\n", "    secrets:\n      charts_publish_token:\n        required: false\n" + "jobs:\n", 1)
# release-oci's header prose names a source for the token, and it changed: CHARTS_PUBLISH_TOKEN at 2.0.0 and 3.5.1
# (header line 134 / 354), PACKAGES_TOKEN at 3.8.0 (header line 409 and the worked example at 447, with "Do not
# copy CHARTS_PUBLISH_TOKEN"). These excerpts are the callee's own wording, so the extraction is tested on it.
H200 = ("#   2. call this workflow with index_channel (and charts_publish_token: secrets.CHARTS_PUBLISH_TOKEN for any\n"
        "#      channel but none) and oci_repo set explicitly\n")
H380 = ("#   2. call this workflow with index_channel (and charts_publish_token: secrets.PACKAGES_TOKEN for any\n"
        "#      channel but none) and oci_repo set explicitly\n"
        "#      The secret is PACKAGES_TOKEN, which exists in all three organisations. Do not copy CHARTS_PUBLISH_TOKEN\n"
        "#      from an older caller: that secret is being deleted.\n"
        "#                charts_publish_token: ${{ secrets.PACKAGES_TOKEN }}\n")
BARE = "on:\n  workflow_call:\njobs:\n  x:\n    runs-on: ubuntu-latest\n"

# What the fake GitHub API serves for the case being run: reset before each case, edited by `serve`.
FIX = {}


def reset_fixtures():
    FIX.clear()
    FIX.update(commits={}, files={(RO_FILE, PROBE_COMMIT): V200}, down=set(), commit_down=set(),
               commit_after={}, commit_hits={})


def serve(path, commit, text):
    """Make `path` read as `text` at `commit`."""
    FIX["files"][(path, commit)] = text


def default_text(path):
    # Unless a case says otherwise: release-oci reads as 2.0.0 (index_channel required), anything else
    # as a callee with no inputs.
    return V200 if path == RO_FILE else BARE


class FakeAPI(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/commits/(.+)", u.path)
        if m:
            ref = urllib.parse.unquote(m.group(3))
            if ref in FIX["commit_after"]:
                # Served this many times, then rate limited: the first reader gets it, a later reader does not.
                FIX["commit_hits"][ref] = FIX["commit_hits"].get(ref, 0) + 1
                if FIX["commit_hits"][ref] > FIX["commit_after"][ref]:
                    return self.reply(403, {"message": "API rate limit exceeded"})
            if ref in FIX["commit_down"]:
                return self.reply(403, {"message": "API rate limit exceeded"})
            if ref in FIX["commits"]:
                return self.reply(200, {"sha": FIX["commits"][ref]})
            if re.fullmatch(r"[0-9a-f]{40}", ref):
                return self.reply(200, {"sha": ref})
            return self.reply(404, {"message": "No commit found"})
        m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/contents/(.+)", u.path)
        if m:
            path = urllib.parse.unquote(m.group(3))
            commit = urllib.parse.parse_qs(u.query).get("ref", [""])[0]
            if path in FIX["down"]:
                return self.reply(404, {"message": "Not Found"})
            text = FIX["files"].get((path, commit), default_text(path))
            return self.reply(200, {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()})
        self.reply(404, {"message": "unknown " + u.path})


def start_fake_api():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeAPI)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


API_URL = ""


def extract_check():
    text = open(WF).read()
    m = re.search(r"python3 -I - <<'PY'\n(.*?)\n\s*PY\n", text, re.S)
    if not m:
        sys.exit("could not find the check heredoc in repository-standard.yaml")
    return textwrap.dedent(m.group(1))


def write(root, rel, content=""):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(content)


def chart(name, repo=None):
    repo = repo or REPO_OF.get(name, NAME)
    url = f"https://github.com/krateo-blueprints/{repo}"
    return (f"apiVersion: v2\nname: {name}\nversion: CHART_VERSION\nappVersion: CHART_VERSION\n"
            f"home: {url}\nsources:\n  - {url}\n")


# A chart's repository, for charts the cases name after a different repository.
REPO_OF = {"krateo-acme-provider-kog": "krateo-acme-provider-kog", "krateo-acme-provider-kog-config": "krateo-acme-provider-kog",
           "acme-kog": "acme-kog", "acme-kog-config": "acme-kog"}


def workflow(paths, with_=""):
    jobs = "".join(f"  j{i}:\n    uses: {p}@{SHA} # 1.0.0\n{with_}" for i, p in enumerate(paths))
    return f"on:\n  push:\njobs:\n{jobs}"


RELEASE_WITH = "    permissions:\n      contents: read\n      packages: write\n    with:\n      index_channel: none\n"


def conforming(root):
    write(root, "chart/Chart.yaml", chart(NAME))
    write(root, "config-chart/Chart.yaml", chart(NAME + "-config"))
    write(root, "LICENSE", "Apache-2.0\n")
    write(root, "README.md", "# acme\n")
    write(root, ".github/dependabot.yml", "version: 2\nupdates:\n  - package-ecosystem: github-actions\n    directory: /\n")
    for d in DOCS:
        write(root, f"docs/{d}", "x\n")
    write(root, "hack/preflight-refs.py", "print('ok')\n")
    write(root, ".github/workflows/preflight-refs.yaml", "on:\n  push:\njobs:\n  p:\n    runs-on: ubuntu-latest\n")
    write(root, ".github/workflows/release-oci.yaml", workflow(USES["release"], RELEASE_WITH))
    write(root, ".github/workflows/lint.yaml", workflow(USES["lint"]))
    write(root, ".github/workflows/security.yml", workflow(USES["security"]))
    write(root, ".github/workflows/release-notes.yaml", workflow(USES["notes"]))
    write(root, API, api("enabled", "enabled"))


# The GET /repos/{owner}/{repo} response the check reads (REPO_API). Without security_and_analysis it is
# what a token without admin rights gets.
API = ".repo-api.json"


def api(scanning=None, push=None, dependabot="enabled"):
    if scanning is None and push is None:
        return json.dumps({"name": NAME})
    return json.dumps({"name": NAME, "security_and_analysis": {
        "secret_scanning": {"status": scanning}, "secret_scanning_push_protection": {"status": push},
        "dependabot_security_updates": {"status": dependabot}}})


def rm(root, rel):
    p = os.path.join(root, rel)
    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)


def move(root, src, dst):
    os.makedirs(os.path.dirname(os.path.join(root, dst)), exist_ok=True)
    shutil.move(os.path.join(root, src), os.path.join(root, dst))


# (case name, rule it must fail, repository name, mutation of the conforming tree)
CASES = [
    ("R1 krateo- prefix", "R1", "krateo-acme-provider-kog", lambda r: (
        write(r, "chart/Chart.yaml", chart("krateo-acme-provider-kog")),
        write(r, "config-chart/Chart.yaml", chart("krateo-acme-provider-kog-config")))),
    ("R1 no -provider-kog/-operator-kog suffix", "R1", "acme-kog", lambda r: (
        write(r, "chart/Chart.yaml", chart("acme-kog")),
        write(r, "config-chart/Chart.yaml", chart("acme-kog-config")))),
    ("R2 chart under helm/<name>/ instead of chart/", "R2", NAME, lambda r: (
        rm(r, "config-chart"), move(r, "chart", f"helm/{NAME}"))),
    ("R2 a third chart directory", "R2", NAME, lambda r: write(r, "extra/Chart.yaml", chart("extra"))),
    # A top-level charts/<name>/ is not a vendored subchart (nothing above it is a chart).
    ("R2 a top-level charts/<name>/ directory", "R2", NAME, lambda r: write(r, f"charts/{NAME}-helper/Chart.yaml", chart(f"{NAME}-helper"))),
    ("R3 chart not named after the repository", "R3", NAME, lambda r: write(r, "chart/Chart.yaml", chart("acme"))),
    ("R3 config chart not <repo>-config", "R3", NAME, lambda r: write(r, "config-chart/Chart.yaml", chart("acme-config"))),
    ("R3 sources still name the repository's former name", "R3", NAME, lambda r: write(
        r, "chart/Chart.yaml", chart(NAME).replace(f"  - https://github.com/krateo-blueprints/{NAME}", "  - https://github.com/krateo-blueprints/krateo-acme-kog"))),
    ("R3 home names another repository", "R3", NAME, lambda r: write(
        r, "config-chart/Chart.yaml", chart(NAME + "-config").replace(f"home: https://github.com/krateo-blueprints/{NAME}", "home: https://github.com/krateo-blueprints/elsewhere"))),
    ("R3 a Composition chart named otherwise, without source-repo", "R3", NAME, lambda r: (
        write(r, "chart/Chart.yaml", chart("acme-network")), write(r, "chart/compositiondefinition.yaml", "kind: CompositionDefinition\n"))),
    ("R3 a Composition chart whose source-repo names another repository", "R3", NAME, lambda r: (
        write(r, "chart/Chart.yaml", chart("acme-network") + "annotations:\n  krateo.io/source-repo: https://github.com/krateo-blueprints/elsewhere\n"),
        write(r, "chart/compositiondefinition.yaml", "kind: CompositionDefinition\n"))),
    ("R3 source-repo outside annotations does not count", "R3", NAME, lambda r: (
        write(r, "chart/Chart.yaml", chart("acme-network") + f"keywords:\n  - krateo.io/source-repo: https://github.com/krateo-blueprints/{NAME}\n"),
        write(r, "chart/compositiondefinition.yaml", "kind: CompositionDefinition\n"))),
    ("R4 hand-written version", "R4", NAME, lambda r: write(
        r, "chart/Chart.yaml", chart(NAME).replace("version: CHART_VERSION\napp", "version: 0.1.0\napp"))),
    ("R4 hand-written appVersion on the config chart", "R4", NAME, lambda r: write(
        r, "config-chart/Chart.yaml", chart(NAME + "-config").replace("appVersion: CHART_VERSION", "appVersion: 0.1.0"))),
    ("R5 no shared release-oci", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(["krateo-platformops/.github/.github/workflows/security.yml"]))),
    ("R5 release-oci without index_channel", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"]))),
    ("R5 release-oci caller without packages: write", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], "    with:\n      index_channel: none\n"))),
    ("R5 dispatchable release-oci caller without chart_version", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], RELEASE_WITH).replace("on:\n  push:\n", "on:\n  push:\n  workflow_dispatch:\n"))),
    ("R5 dispatch defines the chart_version input but never passes it", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], RELEASE_WITH).replace("on:\n  push:\n", "on:\n  push:\n  workflow_dispatch:\n    inputs:\n      chart_version:\n        description: version\n        required: false\n"))),
    ("R5 chart_version only in a comment", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], RELEASE_WITH + "    # chart_version: ${{ inputs.chart_version }}\n").replace("on:\n  push:\n", "on:\n  push:\n  workflow_dispatch:\n"))),
    ("R5 index_channel key with no value on its line", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], "    permissions:\n      packages: write\n    with:\n      index_channel:\n        none\n"))),
    ("R5 publish-chart called beside release-oci", "R5", NAME, lambda r: write(
        r, ".github/workflows/index.yaml", workflow(["krateo-blueprints/charts/.github/workflows/publish-chart.yaml"]))),
    ("R5 release-preflight called beside release-oci", "R5", NAME, lambda r: write(
        r, ".github/workflows/preflight.yaml", workflow(["krateo-blueprints/charts/.github/workflows/release-preflight.yaml"]))),
    ("R5 chart-push used beside release-oci", "R5", NAME, lambda r: write(
        r, ".github/workflows/push.yaml", "on:\n  push:\njobs:\n  p:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"      - uses: krateo-platformops/.github/.github/actions/chart-push@{SHA} # 1.0.0\n")),
    ("R5 a repository-specific release-tag.yaml", "R5", NAME, lambda r: write(
        r, ".github/workflows/release-tag.yaml", "on:\n  push:\njobs:\n  r:\n    runs-on: ubuntu-latest\n")),
    ("R6 no LICENSE", "R6", NAME, lambda r: rm(r, "LICENSE")),
    ("R6 Dependabot without github-actions", "R6", NAME, lambda r: write(
        r, ".github/dependabot.yml", "version: 2\nupdates:\n  - package-ecosystem: pip\n")),
    ("R7 docs bundle missing one page", "R7", NAME, lambda r: rm(r, "docs/api.md")),
    ("R9 publishing repository with secret scanning disabled", "R9", NAME, lambda r: write(r, API, api("disabled", "enabled"))),
    ("R9 publishing repository with push protection disabled", "R9", NAME, lambda r: write(r, API, api("enabled", "disabled"))),
    ("R9 publishing repository with Dependabot security updates disabled", "R9", NAME, lambda r: write(r, API, api("enabled", "enabled", "disabled"))),
    ("R8 no pinned-uses", "R8", NAME, lambda r: write(
        r, ".github/workflows/lint.yaml", workflow([u for u in USES["lint"] if "pinned-uses" not in u]))),
    ("R8 no preflight-refs workflow", "R8", NAME, lambda r: rm(r, ".github/workflows/preflight-refs.yaml")),
]

# Advisory rules (REPOSITORY.md): the case must still PASS (exit 0) and print a warning for its rule.
ADVISORY = {"R8 no preflight-refs workflow",
            "R9 publishing repository with secret scanning disabled", "R9 publishing repository with push protection disabled",
            "R9 publishing repository with Dependabot security updates disabled"}

# Must pass: Chart.yaml files that are not charts of the repository.
PASSES = [
    ("conforms", NAME, lambda r: None),
    ("conforms without a config chart", NAME, lambda r: rm(r, "config-chart")),
    ("a Composition chart named after what it provisions, with source-repo", NAME, lambda r: (
        write(r, "chart/Chart.yaml", chart("acme-network") + f"annotations:\n  krateo.io/source-repo: https://github.com/krateo-blueprints/{NAME}\n"),
        write(r, "chart/compositiondefinition.yaml", "kind: CompositionDefinition\n"))),
    ("a dispatchable release-oci caller that passes chart_version", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], RELEASE_WITH + "      chart_version: ${{ inputs.chart_version || '' }}\n").replace("on:\n  push:\n", "on:\n  push:\n  workflow_dispatch:\n"))),
    ("a dispatch that defines the chart_version input and passes it under with:", NAME, lambda r: write(
        r, ".github/workflows/release-oci.yaml", workflow(USES["release"], RELEASE_WITH + "      chart_version: ${{ inputs.chart_version || '' }}\n").replace("on:\n  push:\n", "on:\n  push:\n  workflow_dispatch:\n    inputs:\n      chart_version:\n        description: version\n        required: false\n"))),
    ("a test fixture's Chart.yaml is not a chart", NAME, lambda r: write(r, "test/fixtures/x/Chart.yaml", chart("x"))),
    ("a vendored subchart is not a chart", NAME, lambda r: write(r, "chart/charts/dep/Chart.yaml", chart("dep"))),
    ("a vendored subchart of the config chart is not a chart", NAME, lambda r: write(r, "config-chart/charts/dep/Chart.yaml", chart("dep"))),
]

# R5 applies to a repository that ships a chart: with none, it makes no finding at all (other rules may).
NO_R5 = [
    ("no Chart.yaml and no release workflow", NAME, lambda r: (
        rm(r, "chart"), rm(r, "config-chart"), rm(r, ".github/workflows/release-oci.yaml"))),
    ("the only Chart.yaml is in a test fixture directory", NAME, lambda r: (
        rm(r, "chart"), rm(r, "config-chart"), rm(r, ".github/workflows/release-oci.yaml"),
        write(r, "test/fixtures/x/Chart.yaml", chart("x")))),
]

# No discovered chart but a release-tag.yaml: R5 is skipped, so it only warns (R2 fails on its own for want of a
# chart, which is not R5's doing). Without a release-tag.yaml, NO_R5 above holds: nothing at all.
WARN_R5 = [
    ("the only Chart.yaml is under examples/, and a release-tag.yaml exists", NAME, lambda r: (
        rm(r, "chart"), rm(r, "config-chart"), rm(r, ".github/workflows/release-oci.yaml"),
        write(r, "examples/x/Chart.yaml", chart("x")), write(r, ".github/workflows/release-tag.yaml", "on:\n  push:\n"))),
    ("no chart at all, and a release-tag.yaml exists", NAME, lambda r: (
        rm(r, "chart"), rm(r, "config-chart"), write(r, ".github/workflows/release-tag.yaml", "on:\n  push:\n"))),
]

NOTICE = "::notice::R9 can't be read"
# (case, repository name, mutation, notices expected): R9 is unread, never passed, when the field is
# absent, and says nothing at all when the repository does not publish.
R9_NOTICES = [
    ("R9 publishing repository, field absent: one notice", NAME, lambda r: write(r, API, api()), 1),
    ("R9 publishing repository, no API response at all: one notice", NAME, lambda r: rm(r, API), 1),
    ("R9 publishing repository, field enabled: nothing", NAME, lambda r: None, 0),
    ("R9 a repository that does not publish, field absent: nothing", NAME, lambda r: (
        write(r, API, api()), rm(r, ".github/workflows/release-oci.yaml")), 0),
    ("R9 a repository that does not publish, field disabled: nothing", NAME, lambda r: (
        write(r, API, api("disabled", "disabled")), rm(r, ".github/workflows/release-oci.yaml")), 0),
    ("R9 publish-chart.yaml counts as publishing", NAME, lambda r: (
        write(r, API, api()), write(r, ".github/workflows/release-oci.yaml",
                                    workflow(["krateo-blueprints/charts/.github/workflows/publish-chart.yaml"]))), 1),
]



def pin(sha, comment, with_=RELEASE_WITH):
    """A release-oci caller pinned at `sha`, whose trailing version comment is `comment`."""
    return f"on:\n  push:\njobs:\n  j0:\n    uses: {RO}@{sha} # {comment}\n{with_}"


NO_IC = "    permissions:\n      contents: read\n      packages: write\n"


def release_at(commit, text, comment, with_=RELEASE_WITH):
    return lambda r: (serve(RO_FILE, commit, text), write(r, ".github/workflows/release-oci.yaml", pin(commit, comment, with_)))


SEC = ".github/workflows/security.yml"
SEC_NEED = callee(scan_level={"required": "true", "type": "string"})
SEC_SOFT = callee(scan_level={"required": "true", "default": "high", "type": "string"})
A, B = "a" * 40, "b" * 40


def security_at(commit, text):
    return lambda r: (serve(SEC, commit, text), write(r, ".github/workflows/security.yml", workflow(USES["security"]).replace(SHA, commit)))


# index_channel is required of a caller only when the callee AT THE PINNED COMMIT declares it. The trailing
# `# x.y.z` comment is never read: where it disagrees with the commit, the commit wins.
CASES += [
    ("R5 pinned at 2.1.0 whose trailing comment claims 1.0.1: the commit wins, index_channel is missing", "R5", NAME,
     release_at(C210, V200, "1.0.1", NO_IC)),
    ("R5 pinned at 2.0.0 without index_channel", "R5", NAME, release_at(C200, V200, "2.0.0", NO_IC)),
    ("R10 caller omits an input its callee requires", "R10", NAME, security_at(A, SEC_NEED)),
    ("R10 a second caller of the same callee omits it too, and is named", "R10", NAME, lambda r: (
        security_at(A, SEC_NEED)(r),
        write(r, ".github/workflows/second.yaml", workflow(USES["security"]).replace(SHA, A)))),
]

def chan(value, secrets=""):
    return "    permissions:\n      contents: read\n      packages: write\n" + secrets + f"    with:\n      index_channel: {value}\n"


TOKEN = "    secrets:\n      charts_publish_token: ${{ secrets.CHARTS_PUBLISH_TOKEN }}\n"
INHERIT = "    secrets: inherit\n"
# R11: a channel other than `none` needs charts_publish_token (release-oci 2.0.0 onward, where index_channel exists).
CASES += [
    ("R11 a channel and no token", "R11", NAME, release_at(C200, V200, "2.0.0", chan("blueprints"))),
    ("R11 a channel that is an expression is treated as not none, and no token", "R11", NAME,
     release_at(C200, V200, "2.0.0", chan("${{ vars.CHANNEL }}"))),
    ("R11 secrets present but not charts_publish_token", "R11", NAME,
     release_at(C200, V200, "2.0.0", chan("operators", "    secrets:\n      other: x\n"))),
]

PASSES += [
    ("R11 a channel and the token passes", NAME, release_at(C200, V200, "2.0.0", chan("blueprints", TOKEN))),
    ("R11 a channel with `secrets: inherit` passes: Actions hands the callee every secret of the caller (explicit, not an accident)",
     NAME, release_at(C200, V200, "2.0.0", chan("pages", INHERIT))),
    ("R11 an expression channel with the token passes", NAME, release_at(C200, V200, "2.0.0", chan("${{ vars.CHANNEL }}", TOKEN))),
    ("R11 `none` and no token passes", NAME, release_at(C200, V200, "2.0.0", chan("none"))),
    ("R11 a quoted \"none\" and no token passes", NAME, release_at(C200, V200, "2.0.0", chan('"none"'))),
    ("R11 pinned below 2.0.0 (index_channel not declared) is silent even with a channel and no token", NAME,
     release_at(C101, V101, "1.0.1", chan("blueprints"))),
    # The live negative control: krateo-platformops/oasgen-provider's own release-oci caller. SHA-pinned to
    # release-oci 3.5.1, index_channel: none, and NO `secrets:` key at all. It must pass.
    ("R11 oasgen-provider's shape: pinned to 3.5.1, index_channel none, no secrets key", NAME, release_at(
        C351, V200, "krateo-platformops/.github 3.5.1",
        "    permissions:\n      contents: read\n      packages: write\n    with:\n      chart_version: ${{ github.event.inputs.chart_version || '' }}\n"
        "      dry_run: ${{ github.event.inputs.dry_run || 'false' }}\n      index_channel: none\n")),
    ("R5 pinned at 1.0.1 (index_channel not declared) passes without it", NAME, release_at(C101, V101, "1.0.1", NO_IC)),
    ("R5 pinned at 1.1.0 (index_channel not declared) passes without it", NAME, release_at(C110, V110, "1.1.0", NO_IC)),
    ("R5 pinned at 2.0.0 with index_channel passes", NAME, release_at(C200, V200, "2.0.0")),
    ("R5 the comment says 2.0.0 but the commit is 1.0.1: the commit wins, passes without index_channel", NAME,
     release_at(C101, V101, "2.0.0", NO_IC)),
    ("R10 a caller pinned where its callee does not yet require the input passes (a newer commit does)", NAME, lambda r: (
        serve(SEC, B, SEC_NEED), security_at(A, BARE)(r))),
    ("R10 required + default is optional", NAME, security_at(A, SEC_SOFT)),
    ("R10 the required input is passed", NAME, lambda r: (
        serve(SEC, A, SEC_NEED),
        write(r, ".github/workflows/security.yml", workflow(USES["security"], "    with:\n      scan_level: ${{ vars.X }}\n").replace(SHA, A)))),
    ("R10 a tag ref is peeled to its commit and the callee read there", NAME, lambda r: (
        FIX["commits"].update({"9.9.9": A}), serve(SEC, A, BARE), serve(SEC, "f" * 40, SEC_NEED),
        write(r, ".github/workflows/security.yml", workflow(USES["security"]).replace(SHA, "9.9.9")))),
]

# R10's output line is the denominator: what was examined, what could not be read, what was not examined,
# and that the control probe ran. (case, mutation, substrings the output must contain)
R10_OUT = [
    ("a repository whose call sites require nothing at all passes, and the probe proves the parse path", lambda r: (
        serve(RO_FILE, SHA, V101)),
     ["5 remote `uses:` line(s) examined, 0 could not be read, 0 local ./ call(s) not examined",
      "0 required input(s) found", "control probe passed (commit 7da11cb60cee)", "secrets are NOT checked here",
      "5 distinct callee fetch(es)"]),
    ("a local ./ call is counted as not examined, never silently skipped", lambda r: write(
        r, ".github/workflows/local.yaml", "on:\n  push:\njobs:\n  l:\n    uses: ./.github/workflows/lint.yaml\n"),
     ["5 remote `uses:` line(s) examined", "1 local ./ call(s) not examined"]),
    ("the conforming repository: required inputs found, probe passed", lambda r: None,
     ["1 required input(s) found", "control probe passed (commit 7da11cb60cee)"]),
]

R11_RENAMED = V200.replace("charts_publish_token", "publish_token")
# R11's output line is its denominator too. (case, mutation, exit code, substrings the output must contain)
R11_OUT = [
    ("an expression channel: counted as one, treated as not none, and the remediation carries the value decision",
     release_at(C200, V200, "2.0.0", chan("${{ vars.CHANNEL }}")), 1,
     ["R11 publish token: 1 release-oci call(s) whose callee declares index_channel, 1 with a channel (1 an expression, "
      "treated as not `none`: the token is required)", "control probe passed (commit 7da11cb60cee)",
      "Decide the value: either pass `charts_publish_token`",
      "or set `index_channel: none` if this repo's charts are installed by the installer and never indexed"]),
    ("a caller pinned below 2.0.0 is counted as not examined, so the silence has a denominator",
     release_at(C101, V101, "1.0.1", chan("blueprints")), 0,
     ["0 release-oci call(s) whose callee declares index_channel", "1 pinned where index_channel is not declared (not examined)",
      "control probe passed (commit 7da11cb60cee)"]),
    # The source secret is an org decision and release-oci only documents a convention in prose, which changed
    # between versions (CHARTS_PUBLISH_TOKEN, later PACKAGES_TOKEN). The rule must not read or repeat it.
    ("the remediation names the decision and the pinned header, and no org secret, at 2.0.0",
     release_at(C200, H200 + V200, "2.0.0", chan("blueprints")), 1,
     ["from the org secret your organisation designates for chart index publishing; release-oci's header at "
      + C200[:12] + " documents the current convention), or use `secrets: inherit`, or set `index_channel: none`"]),
    ("the remediation names the decision and the pinned header, and no org secret, at 3.8.0",
     release_at(C380, H380 + V200, "3.8.0", chan("blueprints")), 1,
     ["from the org secret your organisation designates for chart index publishing; release-oci's header at "
      + C380[:12] + " documents the current convention), or use `secrets: inherit`"]),
    ("the conforming repository: one call, `none`", lambda r: None, 0,
     ["1 release-oci call(s) whose callee declares index_channel, 0 with a channel", "1 `none`", "control probe passed"]),
]

# VOID: the check could not read what it needed. Exit 2, never 0, and the line says it is not a pass.
# (case, mutation, rules that must be reported, substrings the output must contain)
VOIDS = [
    ("a callee that cannot be read", lambda r: FIX["down"].add(SEC), ["R10"],
     ["R10: VOID", "NOT a pass", "1 could not be read", "security.yml@" + SHA]),
    ("a callee fetch that is rate limited", lambda r: FIX["commit_down"].add(SHA), ["R10", "R5", "R11"],
     ["R10: VOID", "HTTP 403", "NOT a pass"]),
    ("the control probe's callee no longer declares the required input", lambda r: serve(RO_FILE, PROBE_COMMIT, V101), ["R10", "R11"],
     ["R10: VOID", "control probe FAILED", "did not declare required `index_channel`", "NOT a pass"]),
    ("the control probe's own fetch fails", lambda r: FIX["commit_down"].add(PROBE_COMMIT), ["R10", "R11"],
     ["R10: VOID", "control probe FAILED", "probe fetch/parse failed", "NOT a pass"]),
    ("release-oci unreadable: R5 cannot decide index_channel, and says so beside R10", lambda r: FIX["down"].add(RO_FILE),
     ["R10", "R5", "R11"], ["R10: VOID", "R5: .github/workflows/release-oci.yaml: cannot read release-oci"]),
    ("R11's probe callee no longer declares charts_publish_token (R10's probe is unaffected)",
     lambda r: serve(RO_FILE, PROBE_COMMIT, V200.replace("charts_publish_token", "other_token")), ["R11"],
     ["R11: VOID", "control probe FAILED", "did not declare index_channel and secret `charts_publish_token`", "NOT a pass"]),
    # The resolver is shared and cached. A caller pinned at the probe's own commit makes R5 fetch that exact
    # callee first, so R10 and R11's call sites read it from the cache. The API then stops serving it (rate
    # limit): R11's probe, which fetches under its own key, must fail on its own, and R10, which reads its
    # probe from the cache, must not.
    ("R11's probe fails on its own when the callee cannot be re-read, though the cache holds it for R5 and R10",
     lambda r: (write(r, ".github/workflows/release-oci.yaml", pin(PROBE_COMMIT, "2.0.0")),
                FIX["commit_after"].update({PROBE_COMMIT: 1})), ["R11"],
     ["R11: VOID", "control probe FAILED", "probe fetch/parse failed: HTTP 403", "NOT a pass"]),
    # The input name is assumed for every caller, so a callee that stops declaring it (a rename) cannot be judged:
    # VOID, never a fail and never a pass, even for a caller with a channel and no token.
    ("a callee at the pinned commit declares no secret named charts_publish_token: the contract changed",
     release_at(C200, R11_RENAMED, "2.0.0", chan("blueprints")), ["R11"],
     ["R11: VOID", "declares secrets ['publish_token'], not `charts_publish_token`", "the callee's secret contract changed",
      "1 whose callee no longer declares `charts_publish_token` (VOID)", "NOT a pass"]),
    ("the same renamed callee for a `none` caller is VOID too: R11 cannot judge a contract it does not know",
     release_at(C200, R11_RENAMED, "2.0.0", chan("none")), ["R11"],
     ["R11: VOID", "the callee's secret contract changed", "NOT a pass"]),
    ("zero remote `uses:` examined", lambda r: [os.remove(os.path.join(r, ".github/workflows", f)) for f in os.listdir(os.path.join(r, ".github/workflows"))],
     ["R10", "R5", "R8"], ["R10: VOID", "no remote `uses:` line was examined", "NOT a pass"]),
]

# Rewrites of the check itself: each breaks one thing R10 depends on, and the case must notice.
# (label, old text, new text, mutation of the tree, rules that must be reported, substrings in the output)
BREAKS = [
    ("the comparison is broken (never reports an omission): the falsifier fires first, VOID",
     "return [n for n in required if n not in passed]", "return []", security_at(A, SEC_NEED),
     ["R10"], ["R10: VOID", "the falsifier did not fire"]),
    ("R11: the token check removed (a caller with a channel and no token is never flagged): the falsifier fires first, VOID",
     'return isinstance(secrets_block, dict) and R11_SECRET in secrets_block', "return True",
     release_at(C200, V200, "2.0.0", chan("blueprints")), ["R11"], ["R11: VOID", "the falsifier did not fire"]),
    ("R11: the `none` exemption removed (every caller without a token is flagged): the falsifier fires first, VOID",
     'ch is not None and ch != "none" and not', "ch is not None and not",
     release_at(C200, V200, "2.0.0", chan("none")), ["R11"], ["R11: VOID", "the falsifier did not fire"]),
    ("the callee is read at a fixed commit instead of the pinned one: the ref-aware pass case fails",
     "contents/{file}?ref={commit}", "contents/{file}?ref=" + "b" * 40, lambda r: (serve(SEC, B, SEC_NEED), security_at(A, BARE)(r)),
     ["R10"], ["omits required input `scan_level`"]),
    ("a ref that is not peeled to a commit (the ref itself is used): a tag cannot be read",
     'commit = api_get(f"repos/{owner}/{repo}/commits/{ref}").get("sha")', "commit = ref",
     lambda r: (FIX["commits"].update({"9.9.9": A}), serve(SEC, A, BARE),
                write(r, ".github/workflows/security.yml", workflow(USES["security"]).replace(SHA, "9.9.9"))),
     ["R10"], ["VOID", "did not resolve to a commit sha"]),
]


def run(check, name, mutate):
    root = tempfile.mkdtemp()
    try:
        reset_fixtures()
        conforming(root)
        mutate(root)
        env = {"ROOT": root, "REPO_NAME": name, "PATH": os.environ["PATH"], "GITHUB_API_URL": API_URL, "GH_TOKEN": "test"}
        if os.path.exists(os.path.join(root, API)):
            env["REPO_API"] = os.path.join(root, API)
        p = subprocess.run([sys.executable, "-I", "-c", check], env=env,
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr
    finally:
        shutil.rmtree(root)


def rules_in(out):
    return sorted(set(re.findall(r"^\s+(R\d+):(?!.*\(advisory\)$)", out, re.M)))


def clean_but_r5(rc, out):
    # R5 is a failure, and some R9 cases drop release-oci to make a repository that does not publish, so
    # R5 may be the one and only failure there; anything else is a deviation these cases do not expect.
    return rules_in(out) in ([], ["R5"]) and rc == (1 if rules_in(out) else 0)


def warned_in(out):
    return sorted(set(re.findall(r"^\s+(R\d+):.*\(advisory\)$", out, re.M)))


def no_org_secret(wf, doc):
    block = re.search(r"# \[rule:R11\].*?# \[/rule:R11\]", wf, re.S)
    entry = re.search(r"\*\*R11[. (].*?(?=\n### |\n## )", doc, re.S)
    i = doc.find("other than `none` passes")
    texts = (block.group(0) if block else "", entry.group(0) if entry else "", doc[i:i + 300] if i >= 0 else "")
    return bool(block and entry and i >= 0) and not any(n in t for t in texts for n in ("CHARTS_PUBLISH_TOKEN", "PACKAGES_TOKEN"))


def main():
    global API_URL
    API_URL = start_fake_api()
    check = extract_check()
    bad = []
    for label, name, mutate in PASSES:
        rc, out = run(check, name, mutate)
        ok = rc == 0
        print(f"{'ok  ' if ok else 'FAIL'} passes: {label}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, rule, name, mutate in CASES:
        rc, out = run(check, name, mutate)
        if label in ADVISORY:
            got = warned_in(out)
            ok = rc == 0 and got == [rule] and rules_in(out) == []
            print(f"{'ok  ' if ok else 'FAIL'} warns:   {label} -> {got}")
        else:
            got = rules_in(out)
            ok = rc == 1 and got == [rule] and warned_in(out) == []
            print(f"{'ok  ' if ok else 'FAIL'} refuses: {label} -> {got}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, name, mutate in NO_R5:
        rc, out = run(check, name, mutate)
        ok = "R5" not in rules_in(out) + warned_in(out) and "rule R5" not in out
        print(f"{'ok  ' if ok else 'FAIL'} no R5:   {label} -> {rules_in(out)}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, name, mutate in WARN_R5:
        rc, out = run(check, name, mutate)
        ok = "R5" not in rules_in(out) and "R5" in warned_in(out)
        print(f"{'ok  ' if ok else 'FAIL'} warns R5: {label} -> failures {rules_in(out)}, warnings {warned_in(out)}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, name, mutate, want in R9_NOTICES:
        rc, out = run(check, name, mutate)
        got = out.count(NOTICE)
        ok = clean_but_r5(rc, out) and got == want and "R9" not in warned_in(out) + rules_in(out)
        print(f"{'ok  ' if ok else 'FAIL'} notices: {label} -> {got}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, name_, mutate, subs in [(a, NAME, b, c) for a, b, c in R10_OUT]:
        rc, out = run(check, name_, mutate)
        ok = rc == 0 and all(x in out for x in subs)
        print(f"{'ok  ' if ok else 'FAIL'} R10 output: {label}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, mutate, want_rc, subs in R11_OUT:
        rc, out = run(check, NAME, mutate)
        r11_line = [l for l in out.splitlines() if l.lstrip().startswith("R11:")]
        ok = rc == want_rc and all(x in out for x in subs) and \
            not any(n in l for l in r11_line for n in ("CHARTS_PUBLISH_TOKEN", "PACKAGES_TOKEN"))
        print(f"{'ok  ' if ok else 'FAIL'} R11 output: {label}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, mutate, rules, subs in VOIDS:
        rc, out = run(check, NAME, mutate)
        ok = rc in (1, 2) and rules_in(out) == sorted(rules) and all(x in out for x in subs) and \
            (rc == 2 if sorted(rules) == ["R10"] else True) and "conforms to the repository standard" not in out
        print(f"{'ok  ' if ok else 'FAIL'} VOID:     {label} -> exit {rc}, {rules_in(out)}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    for label, old, new, mutate, rules, subs in BREAKS:
        if check.count(old) != 1:
            bad.append(label); print(f"FAIL break not applicable ({old!r} found {check.count(old)}x): {label}"); continue
        rc, out = run(check.replace(old, new), NAME, mutate)
        ok = rc in (1, 2) and rules_in(out) == sorted(rules) and all(x in out for x in subs)
        print(f"{'ok  ' if ok else 'FAIL'} broken:   {label} -> exit {rc}, {rules_in(out)}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    # The independence case must be able to tell: with R11's probe reading the shared cache (fresh=True
    # removed), the same tree lets R11 pass quietly, so the probe's own key is what makes it fail.
    label = "R11: probe on the shared cache would pass the independence tree quietly (so the case discriminates)"
    if check.count("*R11_PROBE, fresh=True)") != 2:
        bad.append(label); print("FAIL mutation not applicable: " + label)
    else:
        indep = [v for v in VOIDS if v[0].startswith("R11's probe fails on its own")][0]
        rc, out = run(check.replace("*R11_PROBE, fresh=True)", "*R11_PROBE)"), NAME, indep[1])
        ok = rc == 0 and "R11" not in rules_in(out) and "control probe passed" in out
        print(f"{'ok  ' if ok else 'FAIL'} sensitive: {label}")
        if not ok:
            bad.append(label); print(textwrap.indent(out, "      "))
    # No org secret name appears anywhere in R11's block (comments, messages) or its REPOSITORY.md entry: which
    # secret feeds the input is an organisation decision, and a name written here would go stale like a message.
    wf = open(WF).read()
    doc = open(os.path.join(HERE, "..", "..", "REPOSITORY.md")).read()
    label = "R11's rule block and REPOSITORY.md entry name no org secret"
    ok = no_org_secret(wf, doc)
    print(f"{'ok  ' if ok else 'FAIL'} text: {label}")
    if not ok:
        bad.append(label)
    # The text test must be able to fail: plant each name where it is forbidden and require it to be caught.
    plants = (
        ("a comment inside R11's block", lambda n: (wf.replace("# [rule:R11]\n", "# [rule:R11]\n          # source: " + n + "\n", 1), doc)),
        ("R11's REPOSITORY.md entry", lambda n: (wf, doc.replace("**R11. ", "**R11 (" + n + "). ", 1))),
        ("the REPOSITORY.md sentence on the channel table", lambda n: (wf, doc.replace(
            "other than `none` passes `charts_publish_token`", "other than `none` passes `charts_publish_token` (" + n + ")", 1))),
    )
    # Every name in every region: a check split per name or per region would go unseen by a single plant.
    for what, name, w2, d2 in [(what, n, *plant(n)) for what, plant in plants
                               for n in ("CHARTS_PUBLISH_TOKEN", "PACKAGES_TOKEN")]:
        lab = f"text test catches {name} planted in {what}"
        applied = (w2 != wf) or (d2 != doc)
        ok = applied and not no_org_secret(w2, d2)
        print(f"{'ok  ' if ok else 'FAIL'} mutation: {lab}")
        if not ok:
            bad.append(lab)
    # Each rule block, deleted, must let every case written for it pass.
    blocks = sorted(set(re.findall(r"# \[rule:(R\d+)\]", check)))
    for rule in blocks:
        cut = re.sub(rf"\n[ \t]*# \[rule:{rule}\].*?# \[/rule:{rule}\]", "", check, flags=re.S)
        if cut == check:
            bad.append(f"block {rule} not found"); continue
        mine = [c for c in CASES if c[1] == rule]
        if not mine:
            bad.append(f"rule {rule} has no case"); print(f"FAIL rule {rule} has no case"); continue
        for label, _, name, mutate in mine:
            rc, out = run(cut, name, mutate)
            # Without the block the case passes silently: no failure and, for an advisory rule, no warning.
            ok = rc == 0 and rule not in warned_in(out) and rule not in rules_in(out)
            print(f"{'ok  ' if ok else 'FAIL'} without block {rule}, '{label}' passes silently")
            if not ok:
                bad.append(f"without {rule}: {label}"); print(textwrap.indent(out, "      "))
        for label, mutate, rules, subs in [v for v in VOIDS if rule in ("R10", "R11") and rule in v[2]]:
            rc, out = run(cut, NAME, mutate)
            ok = rule not in rules_in(out) and f"{rule} required inputs" not in out and f"{rule} publish token" not in out
            print(f"{'ok  ' if ok else 'FAIL'} without block {rule}, VOID '{label}' goes quiet")
            if not ok:
                bad.append(f"without {rule}: {label}"); print(textwrap.indent(out, "      "))
        for label, mutate, subs in R10_OUT if rule == "R10" else []:
            rc, out = run(cut, NAME, mutate)
            ok = rc == 0 and "R10 required inputs" not in out
            print(f"{'ok  ' if ok else 'FAIL'} without block {rule}, '{label}' prints no R10 line")
            if not ok:
                bad.append(f"without {rule}: {label}"); print(textwrap.indent(out, "      "))
        for label, mutate, want_rc, subs in R11_OUT if rule == "R11" else []:
            rc, out = run(cut, NAME, mutate)
            ok = "R11 publish token" not in out and "R11" not in rules_in(out)
            print(f"{'ok  ' if ok else 'FAIL'} without block {rule}, '{label}' prints no R11 line")
            if not ok:
                bad.append(f"without {rule}: {label}"); print(textwrap.indent(out, "      "))
        for label, name, mutate in WARN_R5 if rule == "R5" else []:
            rc, out = run(cut, name, mutate)
            ok = "R5" not in warned_in(out) + rules_in(out)
            print(f"{'ok  ' if ok else 'FAIL'} without block {rule}, '{label}' does not warn")
            if not ok:
                bad.append(f"without {rule}: {label}"); print(textwrap.indent(out, "      "))
        for label, name, mutate, want in R9_NOTICES if rule == "R9" else []:
            if want:
                rc, out = run(cut, name, mutate)
                ok = clean_but_r5(rc, out) and NOTICE not in out
                print(f"{'ok  ' if ok else 'FAIL'} without block {rule}, '{label}' prints no notice")
                if not ok:
                    bad.append(f"without {rule}: {label}"); print(textwrap.indent(out, "      "))
    if bad:
        print(f"\n{len(bad)} expectation(s) failed")
        sys.exit(1)
    print(f"\nall {len(PASSES) + len(CASES) + len(NO_R5) + len(WARN_R5) + len(R9_NOTICES) + len(R10_OUT) + len(R11_OUT) + len(VOIDS) + len(BREAKS) + 8} cases and {len(blocks)} rule deletions hold")


if __name__ == "__main__":
    main()
