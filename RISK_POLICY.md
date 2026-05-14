# Risk Policy

## Default posture

Fail closed. The system may collect evidence, compute diagnostics, and produce advisory paper-only reports. It must not authorize live/canary/deploy execution unless a separate reviewed package explicitly does so.

## Hard prohibitions in the evidence PR

- No live submit/cancel/replace.
- No `/exchange` enablement.
- No signer/private-key access.
- No deploy/live/canary/scale-up authorization.
- No runtime policy changes that allow capital consumption.
- No secrets in docs, artifacts, tests, logs, or PR comments.

## Evidence blockers that must remain hard blockers

### Exactness

Cross-venue rows are not actionable unless settlement equivalence is exact:

- same underlying;
- same target threshold;
- same expiry/horizon;
- same settlement source/oracle semantics;
- compatible side polarity.

Missing or ambiguous fields must block actionable EV. Parser improvements are allowed; semantic guesswork is not.

### Probability

Probability must come from a trusted, auditable source. Do not infer it from:

- confidence;
- validation score;
- signal strength;
- governance decision;
- market activity alone.

Missing spot/vol/clock/source provenance blocks probability availability.

### Fees and costs

Fallback fee is not enough for monetization evidence. A fee row is trusted only with:

- non-generic source or artifact;
- verified timestamp;
- finite non-bool fee values;
- explicit mechanics.

Missing adverse-selection/capacity/spread assumptions must block after-cost EV or appear as named unavailable reasons.

### Freshness

Collector timestamps do not prove executable quote freshness. Freshness must be based on provider/book/level timestamp evidence where available. Future, stale, invalid, or missing executable timestamps block readiness.

### Fill and replay

Paper profitability requires fill-qualified replay rows. Missing replay is not zero PnL; it is unavailable evidence.

## Overcaution policy

The project must also avoid choking real edge with unnecessarily broad blockers.

Allowed response to suspected overcaution:

- add counterfactual diagnostics;
- add reason samples and capped exemplars;
- split coarse blockers into narrower blockers;
- repair parsers/provenance plumbing;
- run paper-only smoke tests;
- compare before/after funnel counts.

Forbidden response to suspected overcaution:

- lowering exactness/probability/freshness/fee gates directly;
- defaulting missing costs to zero;
- treating stale books as executable because the spread is attractive;
- letting counterfactual rows reach runtime policy;
- authorizing live because the system is “probably too conservative”.

Counterfactual fields must be explicitly:

- `advisory_only=true`
- `not_for_runtime_policy=true`
- `live_execution_authorized=false`

## Capital policy

Current capital policy: no live capital.

Future tiny canary requires a separate PR/package with:

- documented paper edge;
- OOS/window stability;
- fill/capacity proof;
- explicit caps;
- kill switch defaults on;
- stop conditions;
- live-vs-shadow divergence tracking;
- user approval.

## Premortem-derived risk controls

Most likely failure: building nicer dashboards while structural zeroes remain. Control: every slice must report before/after funnel counts.

Most dangerous failure: weakening gates to create fake positive EV. Control: every gate relaxation must be rejected unless replaced by a narrower proof field and regression tests.

Hidden assumption: all current blockers are correctly scoped. Control: run overcaution audits that identify false negatives without letting them become actionable trades.

## Review requirements

Independent bounded review is required for changes touching:

- exact-equivalence logic;
- probability provenance;
- fee/cost/EV math;
- freshness semantics;
- fill/replay qualification;
- live-adjacent code;
- secret/redaction logic.

Review prompts should be diff-only first and must ask about both:

1. false-positive edge risk;
2. false-negative / overcaution risk.
