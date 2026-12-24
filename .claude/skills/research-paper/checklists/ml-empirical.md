# Checklist: ML / Empirical Computer Science

Load only when `brief.md` marks `checklist: ml-empirical`. Check at Gate 2 (planned) and Gate 6 (reported).

- **Leakage prevention:** Train/validation/test splits are strictly disjoint; preprocessing, scalers, tokenizers, and feature selectors fit on train only.
- **Strong baselines:** Compare against a credible modern baseline and a simple baseline, tuned with comparable effort and compute budget.
- **Ablations & shortcut test (M4):** Include at least one ablation isolating the proposed mechanism and one check ruling out the most obvious dataset shortcut or spurious feature.
- **Variance & seeds:** Report mean and dispersion (SD, SE, or 95% CI) across ≥ 3 fixed random seeds (or cross-validation folds) with the exact number of runs `n`.
- **Statistical comparison:** Report effect sizes and uncertainty; apply paired tests or bootstrap CIs with multiple-comparison correction when comparing models.
- **Hyperparameters & compute:** Record search ranges, selected hyperparameters, hardware, runtime, and exact library versions in `method.md` and `analysis/`.
- **Error analysis & negative results:** Report failure cases, subgroup errors, and any planned ablations or datasets where the method did not improve over baseline.
