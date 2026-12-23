# Stage 6: Verify and freeze

Goal: confirm that the fixes are real and the paper is accurate, then stop changing it.

Use a new session. Load `review.md` and the output of the commands below, not the whole draft.

## 1. Re-review the changes

`RP diff` prints what changed since the snapshot. For each Critical and Major item, compare the diff with its "Fixed when" column, which was written before the revision. Judge the text itself, not the explanation of it: fixed, partly, not fixed, or worse. Then look through the diff for new problems: a stronger verb, a lost hedge, a dropped null result, a changed number.

## 2. Mechanical checks

`RP check --online` runs four checks:

| Check | Finds | Cannot tell |
|---|---|---|
| citations | unknown keys, DOIs that do not resolve, wrong titles, retraction notices | whether the source supports the sentence |
| numbers | unknown `{{keys}}`, values absent from their source, numbers typed by hand | whether the right value was used |
| overlap | 8-word runs shared with stored abstracts and files in `sources/` | copying from anything not stored |
| review | Critical or Major items still open | whether a status is honest |

Fix every ERROR. Go through each WARN and either fix it or tell the user why it is acceptable. `UNVERIFIED` means not checked, so resolve it by hand.

## 3. Does each source support its sentence?

`RP pairs` lists every sentence that has a citation. Compare each with that source's section in `notes.md`, and with the full text for those that carry the argument. Watch for a finding reported more strongly than the source does, a review cited for a primary result, and a specific claim resting on an abstract. Fix the sentence or the citation.

## 4. Similarity

The overlap check is only a screen. If the venue or university provides Turnitin or iThenticate, the user should run it now, on `build/paper.md`, because a hit means rewriting and that has to happen before the freeze.

## 5. Residual items

Anything not fixed becomes a disclosed limitation, a narrower claim, or a return to an earlier stage. The user decides which.

## Gate 6: freeze

Show the result for each Critical and Major item, the check totals, the accepted warnings, and what was not verified. `RP approve 6` reruns the checks online, refuses while an ERROR remains, and then locks the draft, references, results and figures. After this, only layout may change. If a content error turns up later, use `RP reopen 6`, fix it, and recheck only what changed.
