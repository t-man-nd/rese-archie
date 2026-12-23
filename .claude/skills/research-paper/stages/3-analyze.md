# Stage 3: Analyze

Goal: results that anyone can reproduce from the clean data by running one command.

Load `method.md`. Read script output, not data.

## Steps

1. **Script everything.** One entry point, for example `analysis/run.sh`, goes from `data/clean/` to `results/` and `figures/`. Fix seeds and record package versions. Stop on errors and do not hide warnings.

2. **Run the planned analysis first**, exactly as written. Put anything else in a separate file whose name starts with `exploratory_`.

3. **Report fully.** Give effect size and uncertainty as well as p-values, the number of runs or cases behind each figure, and every planned test, including null results.

4. **Suspect good news.** Before accepting a surprising or very strong result, check for a bug, data leakage, a constant that slipped in, a wrong denominator, and a weak baseline. Rerun from a clean state. A surprise that appears once is a possible bug, not a finding.

5. **Qualitative work.** Each theme needs quotations with source IDs, the number of sources behind it, and at least one case that does not fit.

6. **Lock the numbers.** The analysis script, not you, writes `results/values.json`. Include sample sizes and settings that the paper will mention.

```json
{"acc_ours": {"value": 87.3, "text": "87.3%", "source": "results/main.csv"},
 "n_train":  {"value": 12000, "text": "12,000", "source": "results/counts.csv"}}
```

`text` is what readers see. `source` is the file that contains the value.

7. **Tables and figures.** Generate both from `results/`. One message per figure, with units, sample size, and what the error bars mean in the caption.

## Cross-check

1. `RP numbers` confirms that each value occurs in its source file. It can miss a value that matches the wrong cell, so also do step 2.
2. Recompute the 3 to 5 numbers that carry the conclusion by a different route, such as another library or by hand from the counts.
3. Write `results/summary.md`: for each sub-question, the answer, the keys that support it, how firm it is, and the best alternative explanation.

## Gate 3

Show the answer to each sub-question, null results, deviations from the plan, and the results of the cross-check. Approval locks `results/`. If the result contradicts the hypothesis, say so and keep the hypothesis as it was written.
