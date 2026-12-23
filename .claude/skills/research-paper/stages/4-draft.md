# Stage 4: Outline and draft

Goal: a complete draft in which every claim has a source or a result behind it.

Load `brief.md` and `results/summary.md`. Do not start prose before Gate 4 is approved.

## Outline (`outline.md`)

Use the venue's structure. IMRaD suits most empirical papers; reviews, theory papers and many computer science venues use another. For each section give:

- its job in one sentence, and a word budget (budgets add up to the venue limit)
- its claims in order, each with the `{{keys}}` or `[@keys]` that support it
- the table or figure it uses

A claim with no support is removed, or marked `[MISSING]` for the user to settle. Check that every sub-question is raised in the introduction, answered in the results and discussed.

## Gate 4

Show the section list, the one-sentence argument of the paper, and any `[MISSING]` items. After approval, write.

## Draft (`draft.md`)

Order: Methods, Results, Discussion, Introduction, Conclusion, Abstract, Title. For each section load only its outline entry and the notes it cites, write it, and go on.

- **Methods:** what was actually done, taken from `method.md`, the scripts and the logs. Include deviations.
- **Results:** findings without interpretation. All study numbers as `{{key}}`.
- **Discussion:** answer the question first, then compare with the closest prior work, give alternative explanations, limits that would change the conclusion, and practical use.
- **Introduction:** problem, what is known, the gap as worded in `brief.md`, what this paper does.
- **Abstract:** written last, and claims nothing that the body does not.

Write plainly: one point per paragraph, stated first; concrete verbs; no filler about importance; terms used consistently. If the user has earlier papers, ask for one and follow its voice. Write from your notes and not from the source's sentences.

## Before review

Run `RP check --online`. Fix missing keys, unknown citations and sources that do not exist now. Reviewing a draft with false references wastes the review. Then start stage 5 in a new session.
