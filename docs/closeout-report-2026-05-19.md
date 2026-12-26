# ai-screener closeout report

**The project closed on 19 May 2026.** Both matched batches had negative
average paper PnL at the next order-book check. The remaining approaches
produced no candidates eligible for another paper review. The project ended
without authorization for further sampling, funding or live orders.

This retrospective links to the [original decision record][original] and
the supporting summaries preserved in Git. The
[methodology](methodology.md) and [README](../README.md) are in Russian.

## Economic evidence

The final sample contains ten simulated entries in two batches. Paper
profit or loss (PnL) equals the price change to a later exit quote, adjusted
for side and quantity, in USD per entry. Drawdown measures the largest
drop from a previous peak in cumulative PnL, in USD.

| Matched sample | n | Mean | Median | Lower confidence bound (LCB) | Max drawdown |
|---|---:|---:|---:|---:|---:|
| [First batch][first] | 5 | −0.02776486 | −0.01960784 | −0.05139816 | Unreported |
| [Second batch][second] | 5 | −0.05179291 | −0.02666667 | −0.09891846 | 0.25896453 |
| [Combined history][combined] | **10** | **−0.03977888** | **−0.02313725** | **−0.06584117** | **0.39778882** |

The combined row includes both batches. With five entries in each, the two
published means give `(−0.02776486 − 0.05179291) / 2 ≈ −0.03978` USD per
entry. The reporting code rounds each result separately. Recomputing the
pooled median, LCB and drawdown requires more than the two batch averages.

**An earlier snapshot showed a positive mean.** The [17 May record][earlier]
lists five entries, a mean of +0.07924528, a median of 0 and an LCB of
−0.07607547. The [earlier method][cycle] used reference prices from a later
observation cycle. The final history required a follow-up order-book
snapshot linked to the entry file. The earlier summary cannot establish
which entries overlap, so adding its five rows to the ten would be unjustified.

## What the result supports

The [observation and paper records][screening] report zero live submission
attempts and zero orders submitted. The figures above describe simulations.

- **Entry selection.** The [screening record][screening] describes positive
  after-cost assessments for segments. The [simulator](../scripts/run_paper_only_canary.py#L379-L447)
  selected individual contracts by signal family. Those segment labels alone
  cannot establish a positive expected value (EV) for every entry.
- **Execution.** The [entry model](../scripts/run_paper_only_canary.py#L339-L367)
  assumes a full fill at the limit price with zero slippage. The
  [follow-up check](../scripts/run_paper_markout_reprobe.py#L63-L124) uses the best
  bid after a buy or the best ask after a sell. The
  [PnL calculation](../scripts/analyze_money_readiness_snapshot.py#L6333-L6346)
  has no separate fee deduction. It measures a quote change over a variable
  interval. Actual fills and settlement returns remain unknown.
- **Uncertainty.** The [lower bound](../scripts/analyze_money_readiness_snapshot.py#L6401-L6415)
  is `mean − 1.96 × s / √n` with sample standard deviation `s`. Ten selected
  entries can share market risks. The small sample and repeated reviews
  limit how much we can infer about long-run returns. A negative lower
  bound alone cannot establish a negative population mean.

## Why the project stopped

The [initial criteria][metrics] required a positive mean and non-negative
median and LCB. The [implemented review][review] also capped drawdown at
0.25 USD. The combined sample failed all four checks.

The [17 May history commit][history] recorded the second result and added
the rule for `n ≥ 10`, a non-positive mean and a negative LCB. The resulting
blocker was `paper_pnl_lcb_persistent_negative_across_fresh_samples`.
The [19 May closeout commit][decision] added the final recommendation.
The record supports an operational decision to stop. It does not document
a pre-registered stopping rule or an independent confirmation sample.

| Approach | Evidence at closeout |
|---|---|
| Families in the paper sample | [Seven segments][segments] had negative sample means. Of the five proposed follow-ups, [four reused excluded segments and one belonged to an excluded family][quarantine]. |
| Related markets and logical constraints | Missing settlement sources and incomplete fill evidence prevented validation. |
| Single-venue spread discrepancies | Remaining candidates lacked a link to an accepted fair-value estimate. |
| Polymarket and Hyperliquid pairs | No exact settlement match with verified positive after-cost value was established. |
| Liquidity gaps, spread reversion and heuristic expansion | No additional candidate met the requirements for paper review. |

## Final machine-readable state

These are the [recorded output fields][original] from the closing review.
The [candidate report](../scripts/analyze_money_readiness_snapshot.py#L5565-L5588)
uses zero for positive and paper-ready counts when the candidate map is
absent. The [readiness report](../scripts/analyze_money_readiness_snapshot.py#L2282-L2298)
sets `readiness_percent` to zero by design. These fields describe eligibility.
They do not estimate the probability of finding an edge.

```text
usable_source_candidate_row_count=0
alpha_map_positive_edge_candidate_count=0
paper_candidate_pool_additions_ready_count=0
candidate_shortfall_after_generation=5
final_bounded_proof_disproof_attempted=true
project_closeout_review_recommended=true
recommended_operator_decision=close_or_radically_pivot_project_before_more_engineering
money_printing_ready=false
readiness_percent=0
paper_execution_authorized=false
live_execution_authorized=false
```

The [decision logic](../scripts/analyze_money_readiness_snapshot.py#L5659-L5688)
reported the following reasons.

- `zero_usable_candidate_rows_after_final_family_expansion`
- `zero_positive_edge_candidates_after_final_family_expansion`
- `candidate_pool_shortfall_after_final_family_expansion`
- `constraint_graph_lane_falsified`
- `same_venue_strict_fv_lane_falsified`

## Reproducibility

The Git history preserves summaries, the code and the timing of rule changes.
The [existing test](../tests/scripts/test_analyze_money_readiness_snapshot.py#L4698-L4716)
supplies the combined count, mean, median and LCB as inputs. It provides
no independent reconstruction of the sample.

The original `data/observe/artifacts/` files are absent from this checkout.
The [history reader](../scripts/analyze_money_readiness_snapshot.py#L6026-L6049)
orders files by modification time and name. The
[history review](../scripts/analyze_money_readiness_snapshot.py#L6616-L6673)
pairs `paper-only-canary-execution-*.json` with `paper-markout-reprobe-*.json`
by `source_artifact` and keeps the first occurrence of each candidate identity.
Without those files and their order, a reader cannot audit individual
fills, quote times, overlaps, or the full path of cumulative PnL.
Recreating the final candidate counts also requires the [original cycle
and screening inputs](../scripts/analyze_money_readiness_snapshot.py#L9001-L9035).
Collecting current quotes would produce a different sample.

[original]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/reports/2026-05-19-ai-screener-closeout.md
[first]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L521-L545
[second]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L549-L566
[combined]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L567-L579
[earlier]: https://github.com/max-chad/ai-screener/blob/73ebb411fa6f71ced75f14ce108b2a6a192c1df2/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L13-L37
[cycle]: https://github.com/max-chad/ai-screener/commit/ba5ac2cf99c2b9516cbacf2f557c084e5f674b04
[screening]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L17-L41
[metrics]: https://github.com/max-chad/ai-screener/blob/d201b5671d3b27d9b767f586651d33fdaafa2c41/SUCCESS_METRICS.md?plain=1#L70-L81
[review]: https://github.com/max-chad/ai-screener/commit/b5e3c2efab05aff56ae56fb50398621534d438df
[history]: https://github.com/max-chad/ai-screener/commit/1411d3f977c1cad736c9d39b23be4c1c6487c715
[decision]: https://github.com/max-chad/ai-screener/commit/0e19180fb82c44b4e717196fc5fdc56b7a5bc248
[segments]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L596-L604
[quarantine]: https://github.com/max-chad/ai-screener/blob/0e19180fb82c44b4e717196fc5fdc56b7a5bc248/docs/plans/2026-05-17-money-extraction-blocker-action-plan.md?plain=1#L675-L681
