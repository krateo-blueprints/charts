#!/usr/bin/env python3
"""The quoting check (PUBLISHING.md rule 28): what it must find, where it must stay silent, and that it never fails.

The charts are generated here, one per case.

  must find    one unquoted text (or one name without a format) each: exit 0, exactly one warning, on the right line.
  must be      everything the rule allows and everything the check cannot follow: exit 0, no warning, and the chart
  silent       was read.
  crash        a broken values.schema.json: one warning, exit 0, and the other chart is still checked.
  limits       at most 10 annotations, the total in one line, the full list in the step summary.
  mutants      copies of check.py with one rule disabled; the cases must notice each. A mutant whose text is not in
               check.py exactly once is VOID, never a pass.

`run-cases.py --write DIR` only writes a chart with findings to DIR, for the workflow's call of the action.
Needs python3 only.
"""
import ast
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CHECK = os.path.join(ROOT, ".github", "actions", "quoting-check", "check.py")
REQUIRES = os.path.join(ROOT, ".github", "actions", "requires-check", "check.py")
failures = []

STRING = {"type": "string"}
SCHEMA = {
    "type": "object",
    "properties": {
        "title": STRING,
        "count": {"type": "integer"},
        "ratio": {"type": "number"},
        "on": {"type": "boolean"},
        "size": {"type": "string", "enum": ["small", "large"]},
        "port": {"type": ["integer", "string"]},
        "maybe": {"type": ["string", "null"]},
        "image": {"type": "object", "properties": {"repository": STRING, "tag": STRING}},
        "hosts": {"type": "array", "items": STRING},
        "rules": {"type": "array", "items": {"type": "object", "properties": {"host": STRING, "weight": {"type": "integer"}}}},
        "extra": {"type": "object", "additionalProperties": STRING},
        "ref": {"$ref": "#/definitions/text"},
    },
    "definitions": {"text": STRING},
}

# name -> (template, line of the finding)
FIND = {
    "plain": ("metadata:\n  name: {{ .Values.title }}\n", 2),
    "list-item": ("args:\n  - {{ .Values.title }}\n", 2),
    "list-item-key": ("env:\n  - value: {{ .Values.title }}\n", 2),
    "suffix": ("name: {{ .Values.title }}-svc\n", 1),
    "prefix": ("name: svc-{{ .Values.title }}\n", 1),
    "trim-markers": ("name: {{- .Values.title -}}\n", 1),
    "default": ("name: {{ .Values.title | default \"a\" }}\n", 1),
    "default-undeclared": ("name: {{ .Values.other | default \"a\" }}\n", 1),
    "string-function-undeclared": ("name: {{ .Values.other | trunc 63 }}\n", 1),
    "required": ("name: {{ required \"title is required\" .Values.title }}\n", 1),
    "printf": ("name: {{ printf \"%s-x\" .Values.title }}\n", 1),
    "variable": ("{{- $x := .Values.title }}\nname: {{ $x }}\n", 2),
    "variable-object": ("{{- $i := .Values.image }}\nname: {{ $i.tag }}\n", 2),
    "range-element": ("hosts:\n{{- range .Values.hosts }}\n  - {{ . }}\n{{- end }}\n", 3),
    "range-field": ("{{- range .Values.rules }}\nhost: {{ .host }}\n{{- end }}\n", 2),
    "range-key": ("{{- range $k, $v := .Values.extra }}\n{{ $k }}: {{ $v | quote }}\nkey: {{ $k }}\n{{- end }}\n", 3),
    "with": ("{{- with .Values.image }}\nrepository: {{ .repository }}\n{{- end }}\n", 2),
    "root-in-range": ("{{- range .Values.hosts }}\nname: {{ $.Values.title }}\n{{- end }}\n", 2),
    "index": ("tag: {{ index .Values.image \"tag\" }}\n", 1),
    "ref-in-schema": ("name: {{ .Values.ref }}\n", 1),
    "nullable": ("name: {{ .Values.maybe }}\n", 1),
    "inline-if": ("{{ if .Values.on }}name: {{ .Values.title }}{{ end }}\n", 1),
    "flow": ("args: [a, {{ .Values.title }}]\n", 1),
    "multi-line-action": ("a: 1\nname: {{ .Values.title\n  | lower }}\n", 2),
    "after-block-scalar": ("data:\n  a: |\n    x: y\n  b: {{ .Values.title }}\n", 4),
    "in-define": ("{{- define \"x\" -}}\nname: {{ .Values.title }}\n{{- end -}}\n", 2),
}

SILENT = {
    "quote": "name: {{ .Values.title | quote }}\n",
    "squote-first": "name: {{ squote .Values.title }}\n",
    "toJson": "name: {{ .Values.title | toJson }}\n",
    "toYaml": "name: {{ toYaml .Values.title }}\n",
    "nindent": "name: {{- .Values.title | nindent 2 }}\n",
    "double-quoted": "name: \"{{ .Values.title }}-svc\"\n",
    "single-quoted": "name: '{{ .Values.title }}'\n",
    "quoted-inside-plain": "arg: --name=\"{{ .Values.title }}\"\n",
    "quoted-in-flow": "args: [\"--name={{ .Values.title }}\"]\n",
    "integer": "replicas: {{ .Values.count }}\n",
    "number": "ratio: {{ .Values.ratio }}\n",
    "boolean": "on: {{ .Values.on }}\n",
    "int-function": "replicas: {{ int .Values.title }}\n",
    "int64-function": "replicas: {{ .Values.title | int64 }}\n",
    "enum": "size: {{ .Values.size }}\n",
    "int-or-string": "port: {{ .Values.port }}\n",
    "chart-and-release": "a: {{ .Chart.Name }}-{{ .Release.Name }}\nb: {{ .Release.Namespace }}\n",
    "constant": "a: {{ \"x\" }}\n{{- $y := \"z\" }}\nb: {{ $y }}\n",
    "checksum": "sum: {{ .Values.title | sha256sum }}\n",
    "include": "name: {{ include \"x\" . }}\n{{- $n := include \"x\" . }}\nother: {{ $n }}-a\n",
    "undeclared": "a: {{ .Values.other }}\nb: {{ .Values.other.deeper }}\n",
    "undeclared-number-default": "a: {{ .Values.other | default 3 }}\n",
    "unknown-function": "a: {{ lookupSomething .Values.title }}\n",
    "printf-number": "a: {{ printf \"%dGi\" .Values.count }}\n",
    "range-integer": "{{- range .Values.rules }}\nweight: {{ .weight }}\n{{- end }}\n",
    "range-index": "{{- range $i, $h := .Values.hosts }}\nindex: {{ $i }}\n{{- end }}\n",
    "dot-unknown-in-define": "{{- define \"x\" -}}\nname: {{ .title }}\n{{- end -}}\n",
    "variable-of-another-define": "{{- define \"a\" -}}\n{{- $x := .Values.title -}}\n{{- end -}}\n{{- define \"b\" -}}\nn: {{ $x }}\n{{- end -}}\n",
    "block-scalar": "data:\n  a.conf: |\n    name: {{ .Values.title }}\n\n    - {{ .Values.title }}\n  b: >-\n    x: {{ .Values.title }}\n",
    "block-scalar-item": "args:\n  - |\n    echo: {{ .Values.title }}\n",
    "quoted-over-lines": "a: \"first\n  b: {{ .Values.title }}\"\n",
    "yaml-comment": "# name: {{ .Values.title }}\na: 1 # b: {{ .Values.title }}\n",
    "template-comment": "{{/* name: {{ .Values.title }} */}}\n{{- /* a: b */ -}}\n",
    "not-after-a-key": "{{ .Values.title }}\n",
    "braces-as-text": "a: {{ \"{{ .Values.title }}\" }}\n",
    "comment-with-braces": "{{/* }} a: * / {{ .Values.title }} */}}\na: 1\n",
}

FORM_FIND = {
    "name": {"name": STRING},
    "ends-in-Name": {"secretName": {"type": "string", "minLength": 1}},
    "nested": {"list": {"type": "array", "items": {"type": "object", "properties": {"name": STRING}}}},
    "nullable": {"name": {"type": ["string", "null"]}},
}
FORM_SILENT = {
    "pattern": {"name": {"type": "string", "pattern": "^[a-z]+$"}},
    "enum": {"name": {"type": "string", "enum": ["a"]}},
    "format": {"hostName": {"type": "string", "format": "hostname"}},
    "const": {"name": {"type": "string", "const": "a"}},
    "behind-ref": {"name": {"$ref": "#/definitions/n"}},
    "in-allOf": {"name": {"type": "string", "allOf": [{"pattern": "a"}]}},
    "not-a-string": {"name": {"type": "object"}, "userName": {"type": "integer"}},
    "other-names": {"names": STRING, "filename": STRING, "nameSpace": STRING},
}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def chart(d, template=None, schema=SCHEMA):
    write(os.path.join(d, "Chart.yaml"), "apiVersion: v2\nname: case\nversion: 0.0.0\n")
    write(os.path.join(d, "values.schema.json"), schema if isinstance(schema, str) else json.dumps(schema, indent=2))
    if template is not None:
        write(os.path.join(d, "templates", "a.yaml"), template)


def form(props):
    return {"type": "object", "properties": props, "definitions": {"n": {"type": "string", "pattern": "a"}}}


def run(script, path, summary=None):
    env = dict(os.environ)
    env.pop("GITHUB_STEP_SUMMARY", None)
    if summary:
        env["GITHUB_STEP_SUMMARY"] = summary
    p = subprocess.run([sys.executable, "-I", script, "."], capture_output=True, text=True, env=env, cwd=path,
                       timeout=60)
    return p.returncode, p.stdout + p.stderr


def warnings(out):
    return [line for line in out.splitlines() if line.startswith("::warning")]


def cases(script, tmp):
    """The labels of the cases that did not get their answer."""
    bad = []
    everything = [("find/" + k, t, SCHEMA, line) for k, (t, line) in FIND.items()]
    everything += [("silent/" + k, t, SCHEMA, None) for k, t in SILENT.items()]
    everything += [("form-find/" + k, None, form(p), 0) for k, p in FORM_FIND.items()]
    everything += [("form-silent/" + k, None, form(p), None) for k, p in FORM_SILENT.items()]
    for label, template, schema, line in everything:
        d = os.path.join(tmp, label)
        if not os.path.exists(d):
            chart(d, template, schema)
        code, out = run(script, d)
        w = warnings(out)
        read = "1 chart(s), %d template(s) read" % (template is not None)
        ok = code == 0 and read in out and "0 chart(s) not checked" in out
        if line is None:
            ok = ok and not w
        else:
            ok = ok and len(w) == 1 and "rule 28" in w[0]
            if line:
                ok = ok and ("file=templates/a.yaml,line=%d::" % line) in w[0]
        if not ok:
            bad.append("%s: %s" % (label, out.strip()[:300]))
    return bad, len(everything)


def expect(label, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else ": " + detail[:600]))
    if not ok:
        failures.append(label)


def crash_cases(tmp):
    t = os.path.join(tmp, "crash")
    chart(os.path.join(t, "a-broken"), "a: 1\n", "{ not json")
    chart(os.path.join(t, "b-good"), "name: {{ .Values.title }}\n")
    code, out = run(CHECK, t)
    w = warnings(out)
    expect("crash: broken schema JSON warns and exits 0",
           code == 0 and len(w) == 2 and "could not check this chart" in w[0] and "a-broken" in w[0], out)
    expect("crash: the other chart is still checked", "b-good/templates/a.yaml" in out and "1 chart(s) not checked" in out, out)
    empty = os.path.join(tmp, "empty")
    os.makedirs(empty)
    code, out = run(CHECK, empty)
    expect("no chart: exit 0 and says so", code == 0 and "0 chart(s)" in out and not warnings(out), out)
    # An error outside any chart: the summary cannot be written.
    code, out = run(CHECK, t, summary=tmp)
    expect("crash: an unexpected error warns and exits 0", code == 0 and "quoting-check failed" in out, out)
    # A template with an action that never closes must end quickly.
    slow = os.path.join(tmp, "unclosed")
    chart(slow, "a: {{ " + '"x" ' * 2000 + "\n")
    code, out = run(CHECK, slow)
    expect("an action that never closes ends quickly and exits 0", code == 0, out)


def limit_cases(tmp):
    t = os.path.join(tmp, "many")
    chart(t, "".join("k%d: {{ .Values.title }}\n" % i for i in range(25)))
    summary = os.path.join(tmp, "summary.md")
    code, out = run(CHECK, t, summary=summary)
    text = open(summary).read() if os.path.exists(summary) else ""
    expect("limits: 10 annotations and the total", code == 0 and len(warnings(out)) == 10 and "25 finding(s)" in out, out)
    expect("limits: the step summary holds all 25", text.count("\n- templates/a.yaml:") == 25, text)


def discovery_cases(tmp):
    """Charts are found as the requires-check finds them; vendored subcharts are not looked at."""
    def pieces(path):
        tree = ast.parse(open(path).read())
        return [ast.dump(n.value) for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "PRUNE"] + \
               [ast.dump(a) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "charts" for a in n.body
                if not isinstance(a, ast.Expr)]
    expect("discovery: the same PRUNE and charts() as requires-check", pieces(CHECK) == pieces(REQUIRES))
    t = os.path.join(tmp, "vendored")
    chart(os.path.join(t, "helm"), "a: 1\n")
    chart(os.path.join(t, "helm", "charts", "sub"), "name: {{ .Values.title }}\n")
    chart(os.path.join(t, "examples", "e"), "name: {{ .Values.title }}\n")
    code, out = run(CHECK, t)
    expect("discovery: vendored subcharts and examples are not read", code == 0 and "1 chart(s), 1 template(s)" in out
           and not warnings(out), out)


# label -> (text in check.py, what replaces it)
MUTANTS = {
    "templates not judged": ('        if kind(value, schema) != "text":\n            continue\n', "        continue\n"),
    "quoted scalars judged": ("        if value.startswith(('\"', \"'\")):\n", "        if False:\n"),
    "block scalars judged": ('        if value.startswith(("|", ">")):\n', "        if False:\n"),
    "numbers are text": ('    if t and t <= {"integer", "number", "boolean"}:\n        return "safe"\n',
                         '    if t and t <= {"integer", "number", "boolean"}:\n        return "text"\n'),
    "enum ignored": ('    if any("enum" in n or "const" in n for n in nodes):\n', "    if False:\n"),
    "quote does not count": ("        if func in SAFE_OUT:\n            return SAFE\n",
                             "        if func in SAFE_OUT:\n            return args[-1] if args else SAFE\n"),
    "range not followed": ("                    scope.dot = element\n", "                    scope.dot = UNKNOWN\n"),
    "variables not followed": ("            scope.vars[head] = value\n", "            pass\n"),
    "form not judged": ('                        if "string" in types_of(nodes) and not any(\n',
                        '                        if False and not any(\n'),
    "const and format not accepted": ('k in n for n in nodes for k in ("pattern", "enum", "format", "const")',
                                      'k in n for n in nodes for k in ("pattern", "enum")'),
}


def mutant_cases(tmp):
    source = open(CHECK).read()
    for label, (old, new) in MUTANTS.items():
        if source.count(old) != 1:
            expect("mutant %s" % label, False, "VOID: its text is in check.py %d times" % source.count(old))
            continue
        path = os.path.join(tmp, "mutant.py")
        write(path, source.replace(old, new))
        bad, _ = cases(path, os.path.join(tmp, "cases"))
        # A mutant that does not even run proves nothing: at least one case must still get its answer.
        _, total = cases(CHECK, os.path.join(tmp, "cases"))
        expect("mutant %s is caught" % label, 0 < len(bad) < total, "%d of %d cases changed" % (len(bad), total))


def main():
    if sys.argv[1:2] == ["--write"]:
        chart(sys.argv[2], "name: {{ .Values.title }}\n")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        bad, total = cases(CHECK, os.path.join(tmp, "cases"))
        for b in bad:
            expect(b.split(":")[0], False, b)
        expect("%d must-find and must-stay-silent cases" % total, not bad)
        crash_cases(tmp)
        limit_cases(tmp)
        discovery_cases(tmp)
        mutant_cases(tmp)
    if failures:
        print("FAIL: %d" % len(failures))
        return 1
    print("all cases passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
