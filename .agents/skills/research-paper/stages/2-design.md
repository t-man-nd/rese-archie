# Stage 2: Design and data

Goal: a method that can answer the question, fixed before the results are known, and data good enough to use.

Load `brief.md`, plus the matching file in `checklists/` if declared in `brief.md`. Load a section of `notes.md` only to justify a method choice.

## Steps

1. **Match design to question.** A causal question needs an experiment or a stated identification strategy. If the available design supports only association, change the wording of the question now. State the strongest claim this design can support (e.g., descriptive / associational / predictive / causal).

2. **Write the method in `method.md`:**
   - design, and why it was preferred to the best alternative
   - sample or corpus, inclusion and exclusion rules, sample size with justification (power, saturation or resource limit)
   - variables or codes, and how each is measured
   - analysis plan: for each sub-question, the exact test or model, the metric, the baseline, the threshold, and the correction for multiple tests
   - planned robustness checks, including one that would expose the most obvious shortcut or confounder (guards against Failure Mode M4)
   - what will be reported as exploratory
   - threats to validity and the response to each
   - **`## Planned keys` (pre-registration):** list every confirmatory result key, with ablations and robustness checks, one per line in exactly this form: ``- `acc_ours`: primary accuracy on test set``. `RP` rejects a key missing from `results/values.json` or never reported in the draft, so null results cannot be dropped. With no confirmatory numbers, write `none: <reason>`.

   For qualitative work, replace tests with sampling logic, coding procedure, coder agreement or reflexivity, and saturation. For a review, follow `checklists/prisma-review.md` (search strings, screening rules, dual screening and PRISMA counts).

3. **Ethics.** If people, personal data or restricted data are involved, ask about ethics approval, consent and licence before collecting anything. Whether approval is needed is decided by the user's institution, not by you.

4. **Pilot.** Run the whole path on a small sample first. Most design faults show up here at little cost.

5. **Collect and clean.** Keep `data/raw/` unchanged. Every cleaning step is a script in `analysis/` that writes to `data/clean/`. No manual edits.

6. **Check the data** with a script and record its output in `data_report.md`:
   - origin, date, licence, unit of observation
   - rows before and after each cleaning step, with the reason for each loss
   - missing values, duplicates, impossible values, outliers, and the rule applied
   - class or group balance, and who is not represented
   - for models: proof that train and test do not overlap and preprocessing fits on train only
   - verdict: fit for the planned analysis, fit with limits, or not fit

Do not look at outcomes by group or test hypotheses at this stage. Doing so before the plan is locked makes confirmatory claims invalid.

## Gate 2

Show the design in three lines, the analysis plan table, every planned key by name, rows lost in cleaning, and the verdict on the data. Approval locks `method.md`, `data_report.md` and `data/clean/`. A later change is allowed, but it is a deviation: record the reason, approve the gate again, and report it in the paper.
