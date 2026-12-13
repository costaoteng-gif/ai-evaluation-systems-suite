# Limitations

This document lists what the suite does not do, and what its results can and cannot show.

## Scope

- **Synthetic data only.** The bundled fixtures in `data/samples/` are generated with seed 42 and contain seeded defects. They are for demonstration and testing. They are not evidence of how any model or dataset performs in practice.
- **Portfolio project.** The suite has not been run in a production evaluation pipeline, on live annotation work, or on any customer's data.
- **No model calls.** The suite does not call any LLM, API, or network service. It evaluates text and data that you supply. Judge adapters are interfaces only. Evaluators default to `judge_adapter=None` and run offline. `UnconfiguredExternalAdapter` is a placeholder that raises `ExternalAdapterNotConfiguredError` if you pass it in and call it.

## Statistics

- **Kappa is for two raters.** `compute_cohens_kappa` compares two raters. The suite does not implement Fleiss' kappa for more than two raters. For three or more raters, use Krippendorff's alpha.
- **Agreement is not correctness.** High κ or α shows that raters agree. It does not show that they are right. Two raters can agree on the same mistake.
- **Bradley-Terry ratings are relative.** Ratings are comparable only within a connected group of models. The prior term keeps the fit finite; it does not join disconnected groups.
- **Thresholds are conventions.** The 0.800 and 0.667 reliability thresholds come from Krippendorff's guidance. They are not significance tests and do not account for sample size.

## Text checks

- **Groundedness is lexical.** The RAG module measures word overlap after stemming. A correct paraphrase can score low. A claim that reuses the evidence's words while changing the meaning can score high. The suite does not detect semantic contradiction beyond the rules it implements.
- **Refusal and leak detection are pattern-based.** Regex patterns and a Luhn check catch the phrasings and formats the suite knows about. A novel attack phrasing, or a secret in an unusual format, will not be detected.
- **Calibration depends on labels.** Over-refusal and attack success rates are computed against the labels in the dataset. Wrong labels produce wrong metrics.

## Other modules

- **Quantitative reasoning** checks arithmetic against the reference formulas you provide. It does not decide whether a formula is the right one for a problem.
- **Source reliability** uses fixed tier thresholds and recency windows configured in the code. Changing them changes the results.
- **Data quality** reports a summary index. A high index means the checked rules pass. It does not confirm the data is correct, complete for your purpose, or free of errors the rules don't cover.
- **Proposal rubric** scores clarity, completeness, structure, and RFP alignment with rule-based heuristics. It does not assess technical merit, pricing realism, or legal compliance.

## Reproducibility

- **Same environment: identical output.** With the same `--timestamp`, two runs in the same environment produce identical files.
- **Different environment: may differ.** Each report records `fixture_source` as an absolute path, so reports generated in different checkouts differ in that field. One `expected_agreement` value differs in the fourth decimal between Python 3.13.18 (used for the committed examples) and Python 3.11.18. See [VERIFICATION.md](../VERIFICATION.md).

## Not provided

- No user interface, dashboard, or database for storing results over time.
- No authentication, multi-user access, or access control.
- No professional, legal, or financial advice. Reports are evaluation outputs for a human to review.
- No guarantee of compatibility with platform-specific evaluation pipelines.
