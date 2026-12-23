# Stage 5: Review and coach

Goal: find what would get the paper rejected, then fix that first.

## Review with fresh eyes

A reviewer who remembers writing the draft forgives it. Use a new session, or one subagent if the user agrees. Load only `brief.md`, `draft.md`, `results/summary.md` and the venue's criteria. Do not load the outline or earlier discussion.

First run `RP build` and read `build/paper.md`, which shows the text as a reader sees it. Make one pass for each question:

1. **Editor:** does it fit the venue, and is the contribution clear and new against the closest prior work?
2. **Method:** can this design support these claims? Statistics, baselines, leakage, reproducibility.
3. **Field:** is important work missing or misrepresented?
4. **Opponent:** what is the strongest argument that the main conclusion is wrong?

Write findings to `review.md` in this format, which the script reads:

```
Decision: Major

| ID | Severity | Where | Problem | Fixed when | Status |
|----|----------|-------|---------|------------|--------|
| R1 | Critical | Results 4.2 | No baseline without the new module | Ablation row in Table 2, discussed in 4.2 | open |
```

- **Critical:** the main conclusion does not stand. **Major:** a central claim is unsupported or the study cannot be assessed. **Minor:** everything else.
- Every finding points to a place in the text and says what would count as fixed. Write "Fixed when" now, before any revision exists.
- Merge duplicates. Do not add findings to look thorough, and do not soften one to be kind.

## Decision

| Decision | When | Next |
|---|---|---|
| Accept | no Critical or Major | stage 6 |
| Minor | only Minor | fix in one batch, stage 6 |
| Major | at least one Major or repairable Critical | coach, then revise |
| Reject | a Critical that no rewriting can repair | `RP reopen` stage 1, 2 or 3, or stop |

This is a simulated review. It does not predict what a journal will decide.

## Coach (Critical and Major only)

For each one give the root cause, two options with their cost (for example: run the ablation, or narrow the claim), and your recommendation. Group findings with the same cause. The user picks, and may disagree with the reviewer: record the argument and set the status to `rebutted`. Stop here for their choices.

## Revise

1. `RP snapshot` so that stage 6 can see exactly what changed.
2. Fix Critical, then Major. Edit only the affected passages.
3. If new analysis is needed, return to stage 3 with `RP reopen 3`. Never write the result before it exists.
4. Fix all Minor items in a single last pass.
5. Update Status: `fixed`, `partly`, `rebutted`, `limitation` (disclosed in the paper) or `open`.

## Gate 5

Show the decision, what changed for each Critical and Major item, and what is still open. At most two rounds of review; after that, the remaining items are the user's decision.
