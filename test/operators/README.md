# Fixtures for the operator annotations (PUBLISHING.md rule 25)

Each directory is a minimal chart. `right/` is accepted by publishing (some with a warning); `wrong/` is refused; `control/` is a
chart that knows nothing of rule 25 and must not be touched by it. Publishing is `templates/check_marketplace.py` on the chart's
`Chart.yaml` and its `helm template --include-crds` render; `run-cases.py` runs every fixture and proves each rule by disabling
it. Everything informs, nothing blocks an installation: "refuses" is the publisher refusing to index the chart, never the portal
refusing to install it.

Two kinds are new: `krateo.io/kind: operator` (a chart that installs a controller, listed in the Marketplace's Operators) and
`krateo.io/kind: definitions` (a pack of CRDs, not an operator, not listed with them). Rule 25 looks at these two kinds only.

| # | Fixture | What it shows | Publishing | What the portal should show |
|---|---|---|---|---|
| 1 | `right/full` | everything right: two components, two managed ids, a definitions chart, a setup sentence, a pack range | accepts, no warning | The operator with its components, what it manages, its setup sentence as plain text, and the pack requirement judged against the cluster (see 5). |
| 2 | `right/provides-missing` | `provides-component` absent | accepts, WARNS that no blueprint's `requires-<name>` can be met by this operator | The operator in the list; no component is shown as provided, and a blueprint requiring it cannot be shown as met by this operator. |
| 3 | `wrong/manages-unknown` | `manages: ovh`, not an id of rule 24 | REFUSES, naming `ovh` and the allowed ids | Not reachable for a chart published after this rule. For a chart published before it, show the value as written and no icon, never as an id of the table. |
| 4 | `right/manages-two` | `manages: ovhcloud,openstack`, two valid ids | accepts, no warning | Both ids, in the order written. |
| 5 | `right/pack-older` with `right/full` | a `definitions` chart at 1.1.0 (every CRD carries 1.1.0) and an operator whose `requires-example-operator-crd` (the key names the component `example-operator`, the chart is named by `definitions-chart`) is `>= 1.2.0, < 2.0.0` | accepts both: this can only be seen in the cluster, not at publishing | Requirement not met: the version found (1.1.0) is listed beside the range. When CRDs of one pack carry different versions the lowest counts. |
| 6 | `wrong/pack-no-annotation` | a `definitions` chart whose CRD has no `krateo.io/definitions-version` | REFUSES, naming the CRD | For a pack published before this rule: "version unknown", never met and never unmet. |
| 7a | `wrong/setup-too-long` | `setup` of 201 characters | REFUSES | For an older chart that has it anyway: show the text as plain text, cut at 200 characters with a visible cut, never as a failure. |
| 7b | `wrong/setup-markdown` (also `wrong/setup-link`, `wrong/setup-two-lines`) | `setup` with a backtick, a link or two lines | REFUSES | The portal shows `setup` as plain text and never renders Markdown, because charts published before this rule, and other people's charts, may carry it. Show the characters as they are. |
| 8 | `control/old-crds-chart` | an existing chart of CRDs with no `krateo.io` annotation at all | rule 25 says nothing: no finding of its own (the only line is the one the checker prints for any chart with no `kind`, rule 17), and the requires-check finds nothing | Not an operator and not a `definitions` chart: not listed with operators, no version shown. |

Other fixtures: `right/minimal` (kind only: warns about `manages` and `provides-component`), `right/pack` (a healthy `definitions` chart),
`wrong/provides-wrong-name` and `wrong/provides-second-wrong` (a component name no rendered Deployment carries), `wrong/manages-twice`,
`wrong/manages-space`, `wrong/provides-malformed`, `wrong/provides-no-deployment`, `wrong/definitions-chart-bad`, `wrong/kind-unknown`,
`wrong/pack-other-version`, `wrong/pack-v-prefix`, `wrong/pack-second-crd-other`, `wrong/pack-appversion-v`, `wrong/definitions-no-crd`
(kind `definitions` with no CRD) and `wrong/definitions-with-deployment` (kind `definitions` that also runs a Deployment: it is an operator).

Added with `krateo.io/display-name` (rule 17), `krateo.io/install-namespace` and the list form of `definitions-chart` (rule 25). The
run gives the checker `index.yaml` of this folder, which lists `example-definitions` and `example-definitions-b`.

| Fixture | What it shows | Publishing |
|---|---|---|
| `right/full` | a title, `install-namespace: example-system`, two packs in `definitions-chart` | accepts, no warning |
| `right/minimal` | an operator with no title | accepts, WARNS that `display-name` is missing |
| `wrong/display-name-too-long` (61 characters), `wrong/display-name-markdown`, `wrong/display-name-two-lines` | a bad title on an operator | REFUSES |
| `right/pack-title-long` | the same bad title on a `definitions` chart | accepts, WARNS only (other kinds are warned, never refused) |
| `wrong/install-namespace-invalid`, `wrong/install-namespace-two`, `wrong/install-namespace-wrong-kind` | not a DNS label, two names, the key on a `page-set` | REFUSES |
| `wrong/install-namespace-newline`, `wrong/definitions-chart-newline` | a value with a trailing newline (what a YAML block scalar gives) | REFUSES (full match, not `$`) |
| `right/definitions-chart-one` | one pack name, as before | accepts |
| `wrong/definitions-chart-empty`, `wrong/definitions-chart-duplicate`, `wrong/definitions-chart-unknown` | a trailing comma, a name twice, one name of two that is not in the index (the message names that one) | REFUSES |
| `right/pack`, `right/pack-older` | every CRD carries `krateo.io/definitions-chart` = the chart's name | accepts |
| `right/pack-chart-missing` | no CRD carries it | accepts, WARNS once per CRD |
| `wrong/pack-chart-wrong-name` | the CRDs name another chart | REFUSES |

Added with rule 27 (a chart that is given up). These are of kind `page-set`, because the rule holds for every kind.

| Fixture | What it shows | Publishing |
|---|---|---|
| `right/deprecated-full`, `right/deprecated-only` | `deprecated: true` with a reason and a successor, and alone | accepts, no warning |
| `right/deprecated-successor-given-up` | the successor's newest version (1.10.0, not 1.9.0) is itself deprecated | accepts, WARNS |
| `wrong/deprecated-reason-alone`, `wrong/deprecated-successor-alone` | an annotation without `deprecated: true` | REFUSES |
| `wrong/deprecated-reason-too-long` (201 characters), `wrong/deprecated-reason-markdown`, `wrong/deprecated-reason-two-lines` | a bad reason | REFUSES |
| `wrong/deprecated-successor-itself`, `wrong/deprecated-successor-two`, `wrong/deprecated-successor-unknown` | the chart itself, two names, a name that is not in the index | REFUSES |

Placeholders: every name is `example-*` and every registry address is an example one.
