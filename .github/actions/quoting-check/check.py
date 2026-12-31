#!/usr/bin/env python3
"""The quoting check (PUBLISHING.md rule 28). It only warns: it never exits non-zero.

Usage: check.py [DIR]      DIR defaults to the current directory.

YAML reads unquoted text such as `yes`, `1.0` or `a: b` as something else, and a format in the form gives a clear
message at once. For every first-class chart under DIR (found as the requires-check finds them; vendored subcharts
under charts/ are not looked at):

  templates  a text value from .Values written after `key:` or `- ` on a line must end in quote, squote, toJson or
             toYaml, or stand inside quotes. Not reported: numbers and booleans (int, int64, float64, or the type in
             values.schema.json), a value with an enum or const, block helpers (toYaml, nindent, indent, include),
             .Chart.*, .Release.*, constants and checksums.
  form       in values.schema.json a string property called `name`, or ending in `Name`, has a pattern, enum,
             format or const.

The templates are read as text, not rendered. Where the check cannot follow something it stays SILENT rather than
guess, so "no findings" is not a proof. It does not see:

  - what a helper returns (include, template), so a value passed through a helper is not followed;
  - a value whose type it cannot tell: not declared in values.schema.json (or no schema), unless the template itself
    treats it as text (a string default, or a string function such as trunc);
  - variables or `.` set in another file or passed into a define; results of functions it does not know (lookup, ...);
  - a value on a line of its own (under `key:`), and the inside of block scalars (| and >);
  - text that does not come from .Values.

At most 10 annotations are written, then one line with the total; the full list goes to the step summary. A chart
the check fails to read is a warning too. Needs python3 only.
"""
import json
import os
import re
import sys

MAX_ANNOTATIONS = 10
MAX_SUMMARY = 900_000  # GitHub drops a step summary over 1 MiB
PRUNE = {".git", "node_modules", "examples", "example", "__fixtures__", "fixtures", "testdata", "test", "tests",
         "e2e", "sample", "samples", "docs"}


def charts(root):
    # The same discovery as requires-check/check.py (the self-test holds the two together).
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in PRUNE)
        if "Chart.yaml" not in files:
            continue
        parent = os.path.dirname(os.path.abspath(dirpath))
        if os.path.basename(parent) == "charts" and os.path.exists(os.path.join(os.path.dirname(parent), "Chart.yaml")):
            continue  # a vendored subchart
        yield dirpath


# --- values.schema.json -------------------------------------------------------------------------------------------

def expand(schema, node, seen=()):
    """The node and everything it combines with (local $ref, allOf, anyOf, oneOf)."""
    if not isinstance(node, dict) or id(node) in seen:
        return []
    seen = seen + (id(node),)
    out = [node]
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        target = schema
        for part in ref[2:].split("/"):
            target = target.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(target, dict) else None
        out += expand(schema, target, seen)
    for key in ("allOf", "anyOf", "oneOf"):
        for sub in node.get(key) or []:
            out += expand(schema, sub, seen)
    return out


def nodes_at(schema, path):
    """The schema nodes that describe a .Values path. '[]' is an element of a list or of a map."""
    nodes = expand(schema, schema)
    for seg in path:
        found = []
        for n in nodes:
            if seg == "[]":
                subs = [n.get("items"), n.get("additionalProperties")]
            else:
                props = n.get("properties")
                if isinstance(props, dict) and seg in props:
                    subs = [props[seg]]
                else:
                    subs = [n.get("additionalProperties")]
            for s in subs:
                found += expand(schema, s)
        nodes = found
    return nodes


def types_of(nodes):
    out = set()
    for n in nodes:
        t = n.get("type")
        out.update([t] if isinstance(t, str) else t if isinstance(t, list) else [])
    return out - {"null"}


def schema_kind(schema, path):
    """'text', 'safe' or 'unknown' for the value at a path."""
    if not path:
        return "unknown"
    nodes = nodes_at(schema, path)
    if any("enum" in n or "const" in n for n in nodes):
        return "safe"
    if any(n.get("x-kubernetes-int-or-string") for n in nodes):
        return "unknown"
    t = types_of(nodes)
    if t and t <= {"integer", "number", "boolean"}:
        return "safe"
    if t == {"string"}:
        return "text"
    return "unknown"  # not declared, an object or a list, or text-or-number, where quoting would change the meaning


# --- template expressions -----------------------------------------------------------------------------------------
# A value is ('ref', path, stringy), ('text', path), ('safe', is_string) or ('unknown',). `stringy` says the
# template treats the value as text, which counts only when the schema does not declare it.

UNKNOWN = ("unknown",)
SAFE = ("safe", False)
ROOT = ("root",)

TOKEN = re.compile(r'''\s+|(?P<str>"(?:\\.|[^"\\])*"|`[^`]*`|'(?:\\.|[^'\\])*')|(?P<punct>:=|[()|,=])'''
                   r'''|(?P<word>[^\s()|,="'`:]+)|(?P<other>.)''', re.S)

SAFE_OUT = {"quote", "squote", "toJson", "mustToJson", "toRawJson", "mustToRawJson", "toPrettyJson",
            "mustToPrettyJson", "toYaml", "nindent", "indent", "int", "int64", "float64", "atoi", "len", "add",
            "add1", "sub", "mul", "div", "mod", "max", "min", "floor", "ceil", "round", "sha1sum", "sha256sum",
            "adler32sum", "b64enc", "eq", "ne", "lt", "le", "gt", "ge", "not", "empty", "hasKey", "has",
            "hasPrefix", "hasSuffix", "contains", "regexMatch", "kindIs", "typeIs", "semverCompare", "now",
            "unixEpoch", "randAlphaNum", "randAlpha", "randNumeric", "uuidv4"}
# String functions, with the position of the argument whose text they pass on.
STRING_FUNCS = {"trim": -1, "trimAll": -1, "trimSuffix": -1, "trimPrefix": -1, "lower": -1, "upper": -1, "title": -1,
                "untitle": -1, "trunc": -1, "replace": -1, "nospace": -1, "kebabcase": -1, "snakecase": -1,
                "camelcase": -1, "substr": -1, "abbrev": -1, "repeat": -1, "tpl": 0, "regexReplaceAll": 1,
                "regexReplaceAllLiteral": 1}


def kind(value, schema):
    if value[0] == "ref":
        k = schema_kind(schema, value[1])
        if k == "unknown" and value[2] and not nodes_at(schema, value[1]):
            return "text"
        return k
    if value[0] == "text":
        return "text"
    return "safe" if value[0] == "safe" else "unknown"


def name_of(path):
    out = ".Values"
    for seg in path:
        out += "[]" if seg == "[]" else "." + seg
    return out


def combine(values, schema):
    """The value of something built from several values."""
    kinds = [kind(v, schema) for v in values]
    for v, k in zip(values, kinds):
        if k == "text":
            return ("text", v[1])
    return UNKNOWN if "unknown" in kinds or not kinds else SAFE


class Scope:
    def __init__(self, schema):
        self.schema = schema
        self.vars = {}
        self.dot = ROOT

    def field(self, base, parts):
        for i, p in enumerate(parts):
            if base == ROOT:
                if p == "Values":
                    base = ("ref", (), False)
                elif p in ("Chart", "Release", "Capabilities", "Template"):
                    return SAFE
                else:
                    return UNKNOWN
            elif base[0] == "ref":
                base = ("ref", base[1] + (p,), False)
            else:
                return UNKNOWN
        return base

    def word(self, w):
        if re.fullmatch(r"-?\d[\w.]*|true|false|nil", w):
            return SAFE
        if w.startswith("$"):
            name, *parts = w.split(".")
            if name == "$":
                return self.field(ROOT, parts)
            return self.field(self.vars.get(name, UNKNOWN), parts)
        if w.startswith("."):
            parts = [p for p in w.split(".") if p]
            if parts and parts[0] == "Values":
                return self.field(ROOT, parts)
            if parts and parts[0] in ("Chart", "Release", "Capabilities", "Template"):
                return SAFE
            return self.field(self.dot, parts)
        return UNKNOWN

    def pipeline(self, toks, pos):
        """(value, position of the closing parenthesis or the end)."""
        value = None
        while True:
            func, args = None, []
            while pos < len(toks) and toks[pos][1] not in ("|", ")"):
                t, s = toks[pos]
                if s == "(":
                    v, pos = self.pipeline(toks, pos + 1)
                    pos += 1
                    if pos < len(toks) and toks[pos][0] == "word" and toks[pos][1].startswith("."):
                        v = self.field(v, [p for p in toks[pos][1].split(".") if p])
                        pos += 1
                    args.append(v)
                    continue
                if t == "str":
                    args.append(("safe", True, s[1:-1]))
                elif t == "word" and func is None and not args and value is None and re.fullmatch(r"[A-Za-z_]\w*", s) \
                        and s not in ("true", "false", "nil"):
                    func = s
                elif t == "word" and func is None and not args and value is not None:
                    func = s
                elif t == "word":
                    args.append(self.word(s))
                pos += 1
            if value is not None:
                args.append(value)
            value = self.call(func, args) if func else (args[0] if len(args) == 1 else UNKNOWN)
            if pos < len(toks) and toks[pos][1] == "|":
                pos += 1
                continue
            return value, pos

    def call(self, func, args):
        if func in SAFE_OUT:
            return SAFE
        if not args:
            return UNKNOWN
        if func in ("default", "coalesce", "ternary"):
            choices = args[:2] if func == "ternary" else args
            stringy = any(a[0] == "safe" and a[1] for a in choices)
            refs = [a for a in choices if a[0] == "ref"]
            if len(refs) == 1 and all(a[0] in ("ref", "safe") for a in choices):
                return ("ref", refs[0][1], refs[0][2] or stringy)
            return combine(choices, self.schema)
        if func == "required":
            return args[-1]
        if func in STRING_FUNCS:
            at = STRING_FUNCS[func]
            a = args[at] if -len(args) <= at < len(args) else UNKNOWN
            return ("ref", a[1], True) if a[0] == "ref" else a
        if func == "toString":
            return args[-1]
        if func in ("first", "last"):
            a = args[-1]
            return ("ref", a[1] + ("[]",), False) if a[0] == "ref" else UNKNOWN
        if func in ("join", "sortAlpha"):
            a = args[-1]
            return combine([("ref", a[1] + ("[]",), False)], self.schema) if a[0] == "ref" else UNKNOWN
        if func in ("print", "cat"):
            return combine(args, self.schema)
        if func == "printf":
            fmt = args[0][2] if len(args[0]) > 2 else None
            if fmt is None:
                return UNKNOWN
            if "%q" in fmt or fmt.startswith(('\\"', "'")):
                return SAFE
            return combine(args[1:], self.schema) if "%s" in fmt or "%v" in fmt else SAFE
        if func in ("index", "get"):
            base = args[0]
            for key in args[1:]:
                if base[0] != "ref":
                    return UNKNOWN
                literal = key[2] if len(key) > 2 else None
                base = ("ref", base[1] + (literal if literal is not None else "[]",), False)
            return base
        return UNKNOWN  # include, template, lookup and everything not listed


# --- templates ----------------------------------------------------------------------------------------------------

# Every alternative starts with its own character and a comment has one way to match, so no text can make a match
# backtrack. An action that writes output is replaced by one private-use character, its number.
ACTION = re.compile(r'''\{\{(?:-(?=\s))?((?:"(?:\\.|[^"\\\n])*"|`[^`]*`|'(?:\\.|[^'\\\n])*'|'''
                    r'''/\*[^*]*\*+(?:[^/*][^*]*\*+)*/|/(?!\*)|\}(?!\})|[^"`'/}])*?)(?:(?<=\s)-)?\}\}''')
FIRST_MARK = 0xF0000
MARK = re.compile("[\U000F0000-\U000FFFFD]")
KEY = re.compile(r'''^([ \t]*)((?:-(?:[ \t]+|$))*)'''
                 r'''((?:"[^"]*"|'[^']*'|(?:[^\s:#"'\[\]{}|>&*!%@`-]|-(?=\S))(?:[^:#]|:(?=\S)|(?<=\S)#)*)'''
                 r''':(?=[ \t]|$))?[ \t]*(.*)$''')


def actions(text, schema):
    """(skeleton, marks): the template with each action that writes output replaced by a mark, and for each mark the
    line it starts on and the value it writes. Actions that write nothing are removed (their line breaks stay)."""
    scope = Scope(schema)
    stack = []  # (kind, dot outside, variables outside a define)
    out, marks, last, line = [], [], 0, 1
    for m in ACTION.finditer(text):
        out.append(text[last:m.start()])
        line += text.count("\n", last, m.start())
        last = m.end()
        body = m.group(1).strip()
        breaks = "\n" * m.group(0).count("\n")
        start = line
        line += len(breaks)
        if body.startswith("/*"):
            out.append(breaks)
            continue
        toks = [(t.lastgroup, t.group(t.lastgroup)) for t in TOKEN.finditer(body) if t.lastgroup]
        words = [s for _, s in toks]
        head = words[0] if words else ""
        if head == "end":
            if stack:
                what, scope.dot, saved = stack.pop()
                if saved is not None:
                    scope.vars = saved
        elif head == "else":
            if stack:
                scope.dot = stack[-1][1]
                if words[1:2] == ["with"]:
                    scope.dot = scope.pipeline(toks, 2)[0]
        elif head in ("if", "with", "range", "define", "block"):
            stack.append((head, scope.dot, scope.vars if head in ("define", "block") else None))
            if head in ("define", "block"):
                scope.vars, scope.dot = {}, UNKNOWN
            else:
                at, names = 1, []
                while at < len(toks) and words[at].startswith("$") and words[at + 1:at + 2] in ([":="], ["="], [","]):
                    names.append(words[at])
                    at += 2
                value = scope.pipeline(toks, at)[0]
                if head == "with":
                    scope.dot = value
                if head == "range":
                    element = key = UNKNOWN
                    if value[0] == "ref":
                        element = ("ref", value[1] + ("[]",), False)
                        t = types_of(nodes_at(schema, value[1]))
                        key = ("text", value[1]) if t == {"object"} else SAFE if t == {"array"} else UNKNOWN
                    scope.dot = element
                    if names:
                        scope.vars[names[-1]] = element
                        if len(names) == 2:
                            scope.vars[names[0]] = key
                elif names:
                    scope.vars[names[-1]] = value
        elif head in ("template", "break", "continue", "fail"):
            pass
        elif head.startswith("$") and words[1:2] in ([":="], ["="]):
            value = scope.pipeline(toks, 2)[0]
            if words[1] == "=" and value != scope.vars.get(head):
                value = combine([scope.vars.get(head, UNKNOWN), value], schema)
            scope.vars[head] = value
        elif head:
            value = scope.pipeline(toks, 0)[0]
            out.append(chr(FIRST_MARK + len(marks)))
            marks.append((start, value, " ".join(body.split())))
        out.append(breaks)
    out.append(text[last:])
    return "".join(out), marks


def unquoted(skeleton):
    """(mark number, the whole scalar is this one mark) for every mark written unquoted after `key:` or `- `."""
    block, quote = None, None
    for raw in skeleton.split("\n"):
        stripped = raw.strip()
        if block is not None:
            if not stripped or MARK.sub("", stripped) == "" or len(raw) - len(raw.lstrip(" ")) > block:
                continue
            block = None
        if quote:
            if quote in raw:
                quote = None
            continue
        if not stripped or stripped.startswith("#"):
            continue
        m = KEY.match(raw)
        if not m or not (m.group(2) or m.group(3)):
            continue
        indent, dashes, key, value = m.groups()
        value = value.strip()
        if value.startswith(("|", ">")):
            block = len(indent) + (len(dashes) if key else 0)
            continue
        if value.startswith(('"', "'")):
            if value.count(value[0]) < 2:
                quote = value[0]
            continue
        if value.startswith("!"):
            continue
        if value.startswith(("[", "{")):
            value = re.sub(r'''"(?:\\.|[^"\\])*"|'[^']*\'''', '""', value)
        else:
            value = re.split(r"[ \t]#", value)[0].strip()
        for mark in MARK.finditer(value):
            before = value[:mark.start()]
            if before.count('"') % 2 or len(re.findall(r"(?:^|[^A-Za-z])'|'(?:$|[^A-Za-z])", before)) % 2:
                continue
            yield ord(mark.group(0)) - FIRST_MARK, value == mark.group(0)


def check_template(text, schema):
    """[(line, message)] for one template."""
    skeleton, marks = actions(text, schema)
    out = []
    for n, alone in unquoted(skeleton):
        line, value, body = marks[n]
        if kind(value, schema) != "text":
            continue
        fix = "end it with `| quote`" if alone else "put the whole value in quotes"
        out.append((line, "text from %s is written unquoted by `{{ %s }}`: %s (rule 28)" % (name_of(value[1]), body, fix)))
    return out


# --- the form -----------------------------------------------------------------------------------------------------

def check_form(schema, raw):
    """[(line, message)] for the name fields of values.schema.json."""
    out, seen = [], set()

    def line_of(trail):
        at = 0
        for key in trail:
            m = re.compile(re.escape(json.dumps(key)) + r"\s*:").search(raw, at)
            if not m:
                break
            at = m.end()
        return raw.count("\n", 0, at) + 1

    def walk(node, trail, shown):
        if not isinstance(node, dict) or id(node) in seen:
            return
        seen.add(id(node))
        for key, sub in node.items():
            if key == "properties" and isinstance(sub, dict):
                for name, prop in sub.items():
                    where = shown + [name]
                    if name == "name" or name.endswith("Name"):
                        nodes = expand(schema, prop)
                        if "string" in types_of(nodes) and not any(
                                k in n for n in nodes for k in ("pattern", "enum", "format", "const")):
                            out.append((line_of(trail + [key, name]), "the form field %s has no pattern, enum, format "
                                        "or const: give a name its format (rule 28)" % ".".join(where)))
                    walk(prop, trail + [key, name], where)
            elif key in ("items", "additionalProperties"):
                walk(sub, trail + [key], shown)
            elif key in ("definitions", "$defs") and isinstance(sub, dict):
                for name, child in sub.items():
                    walk(child, trail + [key, name], shown + [name])
            elif key in ("allOf", "anyOf", "oneOf", "then", "else", "dependencies"):
                for child in (sub if isinstance(sub, list) else [sub]):
                    walk(child, trail + [key], shown)

    walk(schema, [], [])
    return out


# --- the run ------------------------------------------------------------------------------------------------------

def check_chart(chart):
    """([(file, line, message)], number of templates read) for one chart."""
    found, n = [], 0
    schema, spath = {}, os.path.join(chart, "values.schema.json")
    if os.path.exists(spath):
        with open(spath, encoding="utf-8-sig") as f:
            raw = f.read()
        schema = json.loads(raw)
        if not isinstance(schema, dict):
            schema = {}
        found += [(spath, line, msg) for line, msg in check_form(schema, raw)]
    for dirpath, dirs, files in os.walk(os.path.join(chart, "templates")):
        dirs.sort()
        for name in sorted(files):
            if not name.endswith((".yaml", ".yml", ".tpl")):
                continue
            path = os.path.join(dirpath, name)
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                text = f.read()
            n += 1
            found += [(path, line, msg) for line, msg in check_template(text, schema)]
    return found, n


def escape(text, prop=False):
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def run(root):
    found, broken, n_chart, n_template = [], [], 0, 0
    for chart in sorted(charts(root)):
        n_chart += 1
        try:
            f, n = check_chart(chart)
        except Exception as e:
            why = (str(e).splitlines() or [""])[0]
            broken.append((os.path.join(chart, "Chart.yaml"), 1, "quoting-check could not check this chart, the release "
                           "goes on: %s: %s" % (type(e).__name__, why)))
            continue
        found += f
        n_template += n
    found.sort(key=lambda x: x[0].endswith("values.schema.json"))  # templates first: a form can have hundreds
    for path, line, msg in (broken + found)[:MAX_ANNOTATIONS]:
        print("::warning file=%s,line=%d::%s" % (escape(os.path.relpath(path), True), line, escape(msg)))
    total = ("quoting-check: %d chart(s), %d template(s) read, %d finding(s), %d chart(s) not checked (warnings only)"
             % (n_chart, n_template, len(found), len(broken)))
    if len(broken) + len(found) > MAX_ANNOTATIONS:
        total += "; %d annotations shown, the full list is in the step summary" % MAX_ANNOTATIONS
    print(total)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and (found or broken):
        text = "### " + total.split(";")[0] + "\n\n"
        for path, line, msg in broken + found:
            entry = "- %s:%d: %s\n" % (os.path.relpath(path), line, msg)
            if len(text) + len(entry) > MAX_SUMMARY:
                text += "- the rest is left out: the summary is full\n"
                break
            text += entry
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)


def main(argv):
    try:
        run(argv[1] if len(argv) > 1 else ".")
    except Exception as e:
        print("::warning::quoting-check failed and checked nothing, the release goes on: %s: %s"
              % (type(e).__name__, escape(str(e))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
