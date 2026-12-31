#!/usr/bin/env python3
"""Self-test for the publisher's token check (publish-chart.yaml, "The publish token can write to this
repository").

Runs the step's own shell, read out of publish-chart.yaml, with a stub `gh` on PATH that answers
`gh api -i` as GitHub does (status line, headers, body; exit 1 for an error status) from a list of
planned answers, and a stub `sleep` that only records. Each case names the exit code, the text the
step must print, the calls and the pauses. Only a 401 may be reported as a refused token, and no case
may print the token. Then the fault this exists for is planted, a 403 or 429 taking the 401 branch,
and the hourly-limit case must notice it.

Needs GNU date and jq, as on the runner.
"""
import json, os, re, subprocess, sys, tempfile, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
WF = os.path.join(HERE, "..", "..", ".github", "workflows", "publish-chart.yaml")
STEP = "The publish token can write to this repository"
TOKEN = "ghp_NotARealToken0123456789abcdefghij"
REFUSED = "does not authenticate"
RESET = 1798765500  # 01:05 UTC
HOURLY_MSG = "API rate limit exceeded for user ID 1234."
SECONDARY_MSG = "You have exceeded a secondary rate limit. Please wait a few minutes before you try again."
HOURLY = f"GitHub's hourly request limit is used up, resets at 01:05 UTC; the token was not checked."
UNKNOWN = "GitHub's hourly request limit is used up, the reset time is unknown; the token was not checked."
STILL = "GitHub's secondary rate limit (HTTP"
NOT_CHECKED = "the token was not checked: GitHub gave no usable answer"
NO_WRITE = "authenticates but cannot write"

STUB_GH = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ["STUB_DIR"]
if sys.argv[1:] != ["api", "-i", "repos/krateo-blueprints/charts"]:
    sys.exit("unexpected gh call: " + " ".join(sys.argv[1:]))
plan = json.load(open(os.path.join(d, "plan.json")))
n = sum(1 for _ in open(os.path.join(d, "calls")))
open(os.path.join(d, "calls"), "a").write("call\n")
status, headers, body = plan[min(n, len(plan) - 1)]
if status is None:
    print("error connecting to api.github.com", file=sys.stderr); sys.exit(1)
head = [f"HTTP/2.0 {status} X", "Content-Type: application/json"] + [f"{k}: {v}" for k, v in headers.items()]
sys.stdout.write("\r\n".join(head) + "\r\n\r\n" + (body if isinstance(body, str) else json.dumps(body, indent=2)))
if status >= 300:
    print(f"gh: error (HTTP {status})", file=sys.stderr); sys.exit(1)
'''
STUB_SLEEP = '#!/bin/sh\necho "$1" >> "$STUB_DIR/pauses"\n'


def answer(status, message=None, headers=None, body=None):
    if body is None:
        body = {"message": message} if message is not None else {}
    return [status, headers or {}, body]


def limit(status=403, message=HOURLY_MSG, remaining="0", reset=str(RESET), retry=None):
    h = {}
    if remaining is not None:
        h["X-Ratelimit-Remaining"] = remaining
    if reset is not None:
        h["X-Ratelimit-Reset"] = reset
    if retry is not None:
        h["Retry-After"] = retry
    return answer(status, message, h)


GOOD = answer(200, body={"permissions": {"push": True}})
SECONDARY = limit(message=SECONDARY_MSG, remaining="4000", retry="60")

CASES = [
    # (label, planned answers, exit code, text required, calls, pauses)
    ("a good token passes", [GOOD], 0, None, 1, []),
    ("a token without push right has its own message", [answer(200, body={"permissions": {"push": False}})], 1, NO_WRITE, 1, []),
    ("a 401 is a refused token", [answer(401, "Bad credentials")], 1, REFUSED, 1, []),
    ("the hourly limit fails at once and names the reset", [limit()], 1, HOURLY, 1, []),
    ("the hourly limit as a 429, by the header alone", [limit(429, "Too Many Requests")], 1, HOURLY, 1, []),
    ("the hourly limit by the message alone, no headers", [limit(remaining=None, reset=None)], 1, UNKNOWN, 1, []),
    ("the hourly limit without a reset header", [limit(reset=None)], 1, UNKNOWN, 1, []),
    ("a secondary limit that clears", [limit(message=SECONDARY_MSG, remaining="4000", retry="30"), GOOD], 0, None, 2, ["30"]),
    ("a secondary limit known by Retry-After alone", [limit(429, "slow down", remaining="4000", retry="15"), GOOD], 0, None, 2, ["15"]),
    ("a secondary limit without Retry-After waits a minute", [limit(message=SECONDARY_MSG, remaining="4000"), GOOD], 0, None, 2, ["60"]),
    ("a secondary limit that does not clear", [SECONDARY], 1, STILL, 3, ["60", "60"]),
    ("a Retry-After over the two minutes is not waited for", [limit(message=SECONDARY_MSG, remaining="4000", retry="3600")], 1, STILL, 1, []),
    ("a Retry-After of 0 does not become a busy loop", [limit(message=SECONDARY_MSG, remaining="4000", retry="0")], 1, STILL, 13, ["10"] * 12),
    ("a secondary limit followed by the hourly one", [SECONDARY, limit()], 1, HOURLY, 2, ["60"]),
    ("a 403 that is no limit is not a refused token", [answer(403, "Resource not accessible by personal access token", {"X-Ratelimit-Remaining": "4000"})], 1, NOT_CHECKED, 1, []),
    ("a 500 is not a refused token", [answer(500, "Server Error")], 1, NOT_CHECKED, 1, []),
    ("a 502 with a page for a body", [answer(502, body="<html>bad gateway</html>")], 1, NOT_CHECKED, 1, []),
    ("no HTTP answer at all", [[None, {}, ""]], 1, NOT_CHECKED, 1, []),
    ("a 200 that cannot be read", [answer(200, body="not json")], 1, NOT_CHECKED, 1, []),
    ("a 200 without permissions", [answer(200, body={})], 1, NOT_CHECKED, 1, []),
    ("an answer that repeats the token does not print it", [answer(401, f"Bad credentials {TOKEN}\nsecond line")], 1, REFUSED, 1, []),
]


def step(text):
    m = re.search(rf"- name: {re.escape(STEP)}\n\s+run: \|\n((?:[ \t]+.*\n|\n)+?)(?=\s+- name:|\Z)", text)
    if not m:
        sys.exit(f"step {STEP!r} not found in publish-chart.yaml")
    return textwrap.dedent(m.group(1))


def run(script, plan, token=TOKEN):
    d = tempfile.mkdtemp()
    for name, content in (("gh", STUB_GH), ("sleep", STUB_SLEEP)):
        path = os.path.join(d, name)
        open(path, "w").write(content); os.chmod(path, 0o755)
    json.dump(plan, open(os.path.join(d, "plan.json"), "w"))
    for name in ("calls", "pauses"):
        open(os.path.join(d, name), "w").close()
    env = {"PATH": d + ":" + os.environ["PATH"], "GH_TOKEN": token, "STUB_DIR": d, "HOME": d}
    p = subprocess.run(["bash", "-e", "-c", script], cwd=d, env=env, capture_output=True, text=True, timeout=60)
    calls = len(open(os.path.join(d, "calls")).read().split())
    return p.returncode, p.stdout + p.stderr, calls, open(os.path.join(d, "pauses")).read().split()


def check(script, case):
    """The reasons this case does not hold; empty when it does."""
    label, plan, want_rc, text, want_calls, want_pauses = case
    rc, out, calls, pauses = run(script, plan)
    why = []
    if rc != want_rc:
        why.append(f"exit {rc}, wanted {want_rc}")
    if text and text not in out:
        why.append(f"missing {text!r}")
    if text != REFUSED and REFUSED in out:
        why.append("reported as a refused token")
    if want_rc == 0 and "::error::" in out:
        why.append("an error line on success")
    if calls != want_calls or pauses != want_pauses:
        why.append(f"calls {calls} pauses {pauses}, wanted {want_calls} {want_pauses}")
    if TOKEN in out:
        why.append("the token was printed")
    if any(l and not l.startswith("::") for l in out.splitlines()):
        why.append("output outside an annotation line")
    return why, out


def main():
    script = step(open(WF).read())
    bad = []
    for case in CASES:
        why, out = check(script, case)
        print(f"{'FAIL' if why else 'ok  '} {case[0]}" + (f": {'; '.join(why)}" if why else ""))
        if why:
            bad.append(case[0]); print(textwrap.indent(out.replace("::", ": :").replace(TOKEN, "<token>"), "      "))

    for label, token, text in (("an empty token", "", "PUBLISH_TOKEN is empty"),
                               ("a token with a newline", TOKEN + "\n", "contains whitespace or a control character")):
        rc, out, calls, _ = run(script, [GOOD], token)
        ok = rc == 1 and text in out and calls == 0 and TOKEN not in out
        print(f"{'ok  ' if ok else 'FAIL'} {label} is refused before GitHub is asked")
        if not ok:
            bad.append(label)

    # The planted fault: a limit takes the branch of the refused token again.
    planted, count = re.subn(r"^(\s*)401\)$", r"\g<1>401|403|429)", script, flags=re.M)
    hourly = next(c for c in CASES if c[3] == HOURLY)
    why = check(planted, hourly)[0] if count == 1 else []
    ok = "reported as a refused token" in why
    print(f"{'ok  ' if ok else 'FAIL'} with the limit taking the 401 branch, the hourly-limit case notices")
    if not ok:
        bad.append("planted fault")

    if bad:
        print(f"\n{len(bad)} expectation(s) failed"); sys.exit(1)
    print(f"\nall {len(CASES)} cases, the two early refusals and the planted fault hold")


if __name__ == "__main__":
    main()
