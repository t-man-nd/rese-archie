# Stage 6: Verify and freeze

Goal: confirm that the fixes are real, rule out the 7 AI research failure modes, verify all evidence, then freeze content.

Use a new session. Load `review.md`, and the output of the commands below — not the whole draft.

## 1. Re-review the changes & claim-strength drift

`RP diff` prints what changed since the snapshot and automatically runs a claim-strength & value drift audit. For each Critical and Major item, compare the diff with its "Fixed when" column (written before the revision). Judge the text itself, not the explanation: fixed, partly, not fixed, or worse. Inspect every drift warning: escalated verbs, lost hedges, or dropped `{{key}}` placeholders (including null results).

## 2. Mechanical checks

`RP check --online` finds unknown or dead references, retractions, missing locators, wrong or hand-typed numbers, unreported planned keys, strong wording, broken figures, copied 8-word runs, open review items, drift since the snapshot, and gaps in `audit.md`. It cannot tell whether a passage supports the sentence, whether a figure misleads, or whether a status is honest.

Fix every ERROR. Go through each WARN (`--all` prints the ones cut short) and fix it or record why it is acceptable. `UNVERIFIED` means not checked, so resolve it by hand.

## 3. Sources and figures

- **`RP pairs`** lists every cited sentence with each key's read status. Compare each with `notes.md` (using its `loc:` anchor), and with the full text for core claims. Watch for findings reported more strongly than the source, reviews cited as primary results, and specific claims resting on an abstract. Fix the sentence or citation.
- **`RP figures`** prints the visual checklist. Open and inspect each image before freezing.

## 4. Audit (`audit.md`)

`RP audit` writes the table to fill in: the seven AI research failure modes (Lu et al., 2026) and the items of the checklist declared in `brief.md`. Fill it from what you checked in this session, never from memory.

- **M1–M7:** `CLEAR` must name an existing file or a `{{key}}` as evidence, such as `results/recheck.csv` or `brief.md`, and say what it shows. `SUSPECTED` blocks the freeze. `N/A` needs a reason and is only for M1, M3, M5 and M6 in non-empirical work. `OVERRIDDEN` needs the author's own reasoning.
- **C1, C2, ...:** `REPORTED` and where in the paper, or `N/A` and why.

List accepted warnings and the figure inspection at the bottom.

## 5. Similarity & residual items

The overlap check is only a screen. If the venue or university provides Turnitin or iThenticate, the user should run it now on `build/paper.md` before the freeze. Anything not fixed becomes a disclosed limitation, a narrower claim, or a return to an earlier stage (`RP reopen`).

## Gate 6: freeze

Show the result for each Critical and Major item, the 7-mode audit table, the check totals, the accepted warnings, and what was not verified. `RP approve 6` reruns all checks online and refuses while an ERROR remains, then locks `draft.md`, `refs.json`, `results/`, `figures/`, and `audit.md`. After this, only layout may change. If a content error turns up later, use `RP reopen 6`, fix it, and recheck only what changed.
