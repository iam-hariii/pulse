# Gemini sample evaluation

On 12 December 2026, Pulse sent 11 distinct bundled historical incidents to
gemini-3.1-flash-lite in descending order of revenue gap. The initial smoke
test covered one case. The second run skipped that case and attempted the
remaining ten once each. No request was retried.

| Run | Attempts | Accepted | Accepted selections matching rules | Timeouts |
| --- | ---: | ---: | ---: | ---: |
| Smoke test | 1 | 1 | 1 | 0 |
| Remaining cases | 10 | 9 | 8 | 1 |
| Total | 11 | 10 | 9 | 1 |

The January 28 case kept the first-ranked hypothesis but selected action 3
instead of action 1. The November 15 request timed out after about 30 seconds
and Pulse used its rules. That fallback is excluded from the agreement count.

Reported usage covered ten responses and totaled 15,378 input tokens and
410 output tokens. Usage for the timeout is unknown. These counts cannot
establish total cost.

Agreement measures consistency with the existing rules. Independent labels
are still needed to assess correctness. Before changing the default, have
reviewers choose a hypothesis and action without seeing either prediction,
then compare both methods against their decisions on held-out incidents.

See the [evaluation procedure](operations.md#limited-gemini-evaluation).
