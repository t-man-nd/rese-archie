# Stage 3: Analyze

Goal: results that anyone can reproduce from the clean data by running one command.

Load `method.md`. Read script output, not raw data.

## Steps

1. **Script everything.** One entry point, for example `analysis/run.sh`, goes from `data/clean/` to `results/` and `figures/`. Fix seeds and record package versions. Stop on errors and do not hide warnings.

2. **Run the planned analysis first**, exactly as written. Put anything else in a separate file whose name starts with `exploratory_`.

3. **Report fully.** Give effect size and uncertainty as well as p-values, the number of runs or cases behind each figure, and every planned test — including null results.

4. **Suspect good news (guards M1, M3, M4, M5).** Before accepting a surprising or very strong result, check for a bug, data leakage, a constant that slipped in (suspiciously round numbers or zero variance), a wrong denominator, and a weak baseline. Rerun from a clean state. A first-run surprise that appears without prior literature predicting it is a suspect bug until reproduced from scratch.

5. **Qualitative work.** Each theme needs quotations with source IDs, the number of sources behind it, and at least one disconfirming or negative case.

6. **Lock the numbers.** The analysis script, not you, writes `results/values.json`. Include every key listed in `method.md` (`## Planned keys`) plus sample sizes and settings the paper will mention:

```json
{"acc_ours": {"value": 87.3, "text": "87.3%", "source": "results/main.csv",
              "at": {"row": {"model": "ours"}, "col": "acc"}}}
```

`text` is what readers see. `source` is the file that contains the value, and `at` the exact cell: `row` is a match on columns or a row number from 1; for a JSON source, `at` is a path like `"ours.acc"`.

7. **Tables and figures.** Generate both from `results/`. One message per figure, with units, sample size, and what the error bars mean in the caption. Run `RP figures` and visually inspect every rendered image in `figures/` against its 6-point checklist (axes/units, font legibility, no overlap, error bar definition, scale honesty, match to `values.json`).

## Cross-check

1. `RP numbers` confirms that every pre-registered planned key is present and each value equals its `at` cell. Without `at` it only looks for the number anywhere in the file.
2. Recompute the 3 to 5 numbers that carry the conclusion by a different route, such as another library or by hand from the counts.
3. Write `results/summary.md`: for each sub-question, the answer, the keys that support it, how firm it is, any null results, deviations from `method.md`, and the best alternative explanation.

## Gate 3

Show the answer to each sub-question, null results, deviations from the plan, visual figure check status, and the results of the cross-check. Approval locks `results/`. If the result contradicts the hypothesis, say so and keep the hypothesis as it was written.
