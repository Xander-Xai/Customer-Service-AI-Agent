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
