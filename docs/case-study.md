# Case study · Where did checkout activity fall?

On December 20, 2020, the historical sample recorded **$1,399.00** in
revenue. Pulse expected **$7,721.14** from its rolling baseline. The
**$6,322.14 gap** was 81.88% of that expectation.

The first question for Payments Engineering is whether shoppers encountered
a payment problem or whether the site stopped recording payment events.

## What the reviewer sees

Open [the walkthrough](media/pulse-demo.webm) or select
`PULSE-HIST-20201220` in the dashboard. Payment-information events per
checkout fell from an expected 0.3550 to 0.1653, a 53.43% relative decline.
This counts events. A shopper can generate multiple events, so these ratios
cannot establish the percentage of people who completed checkout.

Pulse assigns P0 and recommends a 15-minute response. The reviewer can
approve an investigation, reject it, or ask for more evidence before deciding.
Approving a review records the decision and leaves the payment system unchanged.

## Investigation plan

1. Compare form validation failures and gateway errors with the previous
   comparable period. Segment by device and payment method if available.
2. Compare payment events with server-side checkout records. A tracking
   change could cause a drop even when transactions succeed.
3. If an intervention is justified, record its time, watch payment events
   per checkout in equal windows and check actual purchases independently.

The bundled sample lacks gateway and application logs. The cause remains
unconfirmed. The aggregate **$42,702.94** across 11 incidents describes
baseline gaps. No recovered revenue has been measured. The separate INR
slider changes an assumption about synthetic failures and has no bearing
on this USD estimate.

## Reproduce the numbers

After the [local build](../README.md), inspect the selected record in
`data/generated/historical_incident_contexts.jsonl`. Subtract actual from
expected, then divide the difference by expected to obtain the gap fraction.
The [documentation tests](../tests/unit/test_documentation.py) check the
example against the packaged fixture and replay the API examples in memory.
