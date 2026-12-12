# Cloud rehearsal options

**Recommendation** — Keep the local demo running until billing, the reviewer,
an approved budget and a staging subnet are available. Then use one four-hour
staging window with synthetic events. Validate recovery before considering
continuous operation. No infrastructure is provisioned by this document.

## Planning estimates

The optional host in [Terraform](../infrastructure/terraform/optional.tf) is
a Linux e2-medium VM with a 30 GiB balanced persistent boot disk. Mumbai is
the default region. For planning, use [a regional on-demand compute
estimate](https://instances.usage.ai/gcp/compute/e2-medium) of USD 0.0402 per
hour and check it against [Google Cloud pricing](https://cloud.google.com/products/compute/pricing)
and the [pricing calculator](https://cloud.google.com/products/calculator) before approval.
Rates vary by date, account and currency.

| Option | Compute time | VM only | With optional dedicated Public NAT, before traffic |
| --- | ---: | ---: | ---: |
| Local replay | 0 hours | $0 | No gateway |
| Staging rehearsal | 4 hours | $0.16 | $0.19 |
| Continuous operation | 730 hours | $29.35 | $34.02 |

The last column assumes a new gateway for one VM and one address, both
retained only during the stated hours. [Google Cloud NAT pricing](https://cloud.google.com/nat/pricing)
adds $0.0014 per VM-hour, $0.005 per address-hour and $0.045 per GiB processed.
The template expects an existing network. It does not create a NAT gateway.

**These are partial estimates.** Add 30 times the quoted regional balanced
disk price per GiB-month for a full month of retention. For example, at an
illustrative $0.12 per GiB-month the disk would add $3.60. Confirm the
actual rate and retention period. The host has deletion protection and
the disk is retained. Stopping the VM does not remove the disk or gateway.

Allow separately for registry images, Pub/Sub, Cloud Storage, BigQuery,
logging, metrics, backup storage and operations, egress, model usage and tax.
At 48 snapshots per day for 30 days, a constant 10 MiB per snapshot would
consume about 14.1 GiB before soft deletion and data growth. Do not treat
budget notifications as spending limits.

## Sign-off and stop conditions

1. Record the approved duration, currency and total estimate including disk
   and network. Confirm identity, region, Terraform state and staging isolation.
2. Inspect the plan and existing resources. Obtain separate approval for
   billing, provisioning and any changes to cloud permissions.
3. Test the protected API, publish synthetic messages to the isolated staging
   queue, verify deduplication and backlog drainage, and measure mixed reads
   and writes. Verify a real alert notification and restore a fresh backup.
4. Stop the rehearsal if the approved window expires, access controls fail
   or costs exceed the approved scope. Reconcile retained disks, storage,
   addresses and gateway hours. Preserve the evidence and obtain approval
   before removing persistent resources.
