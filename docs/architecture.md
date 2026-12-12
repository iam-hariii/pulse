# How Pulse works

## Running system

```mermaid
flowchart LR
  Viewer[Viewer or reviewer] -->|HTTP| API[WSGI API]
  Producer[Synthetic producer] -->|JSON| API
  API -->|Serve| Page[Dashboard snapshot]
  API <-->|Decisions and payment windows| DB[(SQLite)]
  Pull[Pub/Sub worker] -->|Committed batches| DB
  API --> Signals[Structured logs]
  Pull --> Signals
  DB -->|Online backup| Copy[Verified snapshot]
```

The hosted dashboard reads review history on load and refreshes payment windows
every 15 seconds. New payments change the windows. They do not regenerate
historical incidents or forecasts. The standalone HTML file keeps decisions
in browser storage and cannot submit a server review.

## From inputs to decisions

```mermaid
flowchart TD
  A[GA4 daily aggregates in USD] --> B[Rolling baseline and anomaly scores]
  B --> C[Revenue drivers and ranked hypotheses]
  C --> D[Recommended actions and incident contexts]
  D --> E[Rules or constrained provider selection]
  A --> F[Weekday forecast backtest]
  E --> G[Review dashboard]
  F --> G
  H[Synthetic INR payment streams] --> I[Validate and deduplicate]
  I --> J[Hourly attempts and failures]
  J --> K[Matched baseline and recovery scenario]
  K --> G
  G --> L{Human decision}
  L --> M[Rejected]
  L --> N[Approved]
  N --> O[Measured outcome]
```

The packaged fixture already includes prepared contexts. The default build
loads them and computes forecasts, selections and payment aggregates. It does
not contact BigQuery. The upstream transformations are in [scripts](../scripts).
Model output can select a ranked hypothesis and action from the same incident.
Invalid or incomplete choices fall back to rules. The operator owns the decision.

## Proposed private Google Cloud deployment

```mermaid
flowchart LR
  CI[GitHub Actions] -->|Federated identity| Registry[Artifact Registry]
  CI -->|Manual release over IAP| VM
  Registry -->|Image digest| VM
  subgraph VM[Private Compute Engine host]
    API[Protected API] --> Store[(Persistent SQLite volume)]
    Worker[Optional worker] --> Store
    API --> Agent[Ops Agent]
    Worker --> Agent
  end
  Source[Source subscription] --> Worker
  Worker -->|Rejected bytes| Dead[Dead-letter topic and review subscription]
  Store -.->|Manual export and upload| GCS[Private staging bucket]
  GCS -.->|Separate load job| BQ[Partitioned BigQuery table]
  Agent --> Logs[Cloud Logging]
  Logs --> Monitor[Cloud Monitoring policies]
  Source --> Monitor
  Monitor --> Channel[Verified notification channel]
```

The VM, monitoring and budget settings are opt-in. Terraform creates an empty
regional secret container. Supplying secrets and granting access are separate
operator decisions. The automated rollout handles the API only. It refuses
an active or stopped worker in the same project. See the [infrastructure
guide](../infrastructure/terraform/README.md) and [release runbook](runbooks/release.md).

## Decisions and trade-offs

| Decision | Benefit | Limit or trigger to revisit |
| --- | --- | --- |
| SQLite in WAL mode on one host | Review and audit writes commit together. Readers can see the last committed state during a write. | A host failure interrupts service. Evaluate a managed database before horizontal scaling. |
| Commit before acknowledging Pub/Sub | A lost acknowledgement can be retried using stream, tenant and event ID. | Reject publication can repeat. Reconcile with source subscription and fingerprint. |
| Cache one serialized windows response up to 4 MiB | Repeated polling avoids recomputing the same aggregates. | Any database commit can invalidate it. Measure a mixed workload before sizing production. |
| Preserve separate currencies and sources | A simulated recovery assumption cannot inflate the observed USD estimate. | The dashboard cannot infer a combined financial return. |
| Use a shared reviewer workspace | A small trusted team can reproduce the workflow. | There is no per-tenant access isolation. Keep customer data out. |
