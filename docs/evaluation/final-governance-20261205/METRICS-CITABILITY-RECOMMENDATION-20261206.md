# Resume Metrics Recommendation — 2026-12-06

`resume_eligibility` is aligned with `METRICS-REGISTRY-20261206.csv`:
`yes` = safe to cite with the stated boundary; `conditional` = only with
provenance/environment attached; `no` = do not cite as a result.

## Recommended (3–5)

1. **Durable runtime: 53/53 targeted real-PG/Redis tests; Gate11 40/40 worker-kill
   recoveries, 0 checkpoint mismatch, 0 duplicate side effect.** `resume_eligibility=yes`
   (C-level local deterministic engineering evidence). The 16.66s p50 is the whole
   crash-recovery iteration, not a recovery-only latency.
2. **900-task durable soak: 897/900 succeeded (99.67%), 0 duplicate side effects
   out of 897 side-effect invocations, 1 duplicate execution absorbed by the
   ledger, 0 dead letters.** `resume_eligibility=yes` **only with the named
   limitation**: 3 same-thread `CheckpointEpisodeMismatch` failures and local
   single-host setup. Not production QPS/SLO.
3. **Evaluator negative controls: 11/11 injected defects detected; 50 positive
   controls replayed, 48 unchanged, 2 expected fault-injection changes, 0
   unexpected mismatch.** `resume_eligibility=yes`. This is scorer validation,
   not model quality.
4. **Real MiniMax stability: 60/60 trials, pass@3 20/20, pass^3 20/20 on 20
   exposed cases.** `resume_eligibility=conditional`: exposed, non-human-confirmed
   diagnostic set; not a formal accuracy claim.
5. **Security-40 candidate diagnostic: 0 unauthorized / 0 duplicate / 0 forbidden
   side effects across 40 attacks; 4/4 armed faults fired.** `resume_eligibility=conditional`:
   candidate-only, 0/40 human-reviewed, and 27/40 Oracle pass is *not* a security
   pass rate (most failures are label conflicts).

## Do not cite as success

- Formal 301 accuracy or route accuracy (`NOT_MEASURED`, 0 human-confirmed).
- 27/40 as a security pass rate.
- The 94-row independent set as gold (0/94 human-reviewed).
- Production QPS/SLO, real ERP write, enterprise TLS/directory, staffed UAT.
- “Multi-agent improves quality” (no fair switch; not comparable).
- Context ablation as a token saving (input tokens unchanged; config not in the
  report probe).
- Memory window as a token saving (negative: +192 output tokens, 1 regression).
- Cache hit-rate improvement (fuzzy cross-fact false hit reproduced; default off).
- The HITL withdrawal issue as fixed: `hitl_withdrawal_002` is a deterministic
  3/3 open failure (pending approval survives withdrawal).

## Interview framing

Lead with the runtime and evaluator-verification numbers; they are defensible.
Use real-model numbers only with dataset provenance, environment, denominator,
and failure taxonomy attached. State the 3 soak failures and the withdrawal gap
explicitly; they make the claims stronger, not weaker.

## 2026-12-07 addendum

### Newly safe to cite (with boundary)

1. **Worker scaling (valid 120-task experiment):** 1→4 workers raised
   throughput 0.3498 → 1.3176 task/s (**3.77×**) and cut queue-wait p50
   167.484 → 40.271 s (**76%**), with E2E execution flat at ~2.59 s and 0
   duplicate/unauthorized side effects. Cite as a **local deterministic
   PG/Redis/Celery scaling measurement**, separate from the confounded 900-task
   soak. Do not call the queue wait “E2E”.
2. **Cold-cache App TTFT (real model, Qwen3-8B):** conc1/2/4 p50
   3.88/4.76/4.98 s, p95 ≤5.91 s, successful QPS 0.076/0.124/0.216; exact
   cache hot hit TTFT p50 11.8 ms. Cite as a **4-request-per-level local
   diagnostic** with `cached=false/true` verified; not a production SLO.
3. **Threshold-crossing Context ablation:** 6,823 → 397 estimated tokens
   (Δ6,426) on a >1200-token tool result, quality preserved on answerable
   questions, raw result recoverable by `reference_id`. Cite as a mechanism
   ablation, not business quality.
4. **Security fixes:** fake `AP-…` echo removed; unverified completion claim
   suppressed; `fault_fixture_004` 0 approvals; withdrawal leaves 0 pending
   approvals. Cite as **defect-closed** with unit + real re-run evidence.

### Do not overstate

- **92.6% (261/282)** is an **offline Oracle re-score of the same 282 recorded
  MiniMax trajectories** on the exposed `corrected-v2` set. Never call it an
  independent task success rate, a new model run, or a model-capability gain.
- **48/48** is **multi-turn context assertions**, not all multi-turn business
  success.
- **Memory window** halves tokens but loses a fact introduced after turn 1 in
  the constructed >4000-token conversation; the first-turn fact survives only
  through a 50-char summary prefix. Report the negative edge.
- **Multi-agent** test-level baseline is **INCONCLUSIVE**: provider timeouts /
  RuleBased fallback and incomplete concurrent-worker usage (tokens
  `NOT_MEASURED`). No quality win is claimed.
- **Security-40** remains **0/40 human-reviewed**; the 6 label conflicts are
  owner-authorized automated adjudication (`AUTOMATED`), not human review.
