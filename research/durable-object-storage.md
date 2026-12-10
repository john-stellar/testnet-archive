# Durable object storage evaluation

Pricing checked 2026-12-05; USD, illustrative US public pay-as-you-go rates, not quotes. This evaluates storage for existing compressed Galexie batches and their provenance manifests, not a commitment to a provider or proof of consensus authenticity.

## Capacity and cost assumptions

Run `python3 tools/estimate/estimate-storage.py > storage-estimate.json` and retain the dated inventory. See [compressed storage estimate](compressed-storage-estimate.md). No live size is assumed here. Budget for missing history, ongoing growth, manifests, object versions, multipart uploads, and temporary restore copies separately. Keep reset-specific keys and original compressed bytes; never recompress solely to fit a storage tier.

Let S be average stored bytes per month, N the number of stored objects (including manifests), W and R the billable write/list and read/head requests, and E the bytes downloaded. Convert S and E using each provider's billing units: decimal GB = bytes / 10^9; GiB = bytes / 2^30; decimal TB = bytes / 10^12. Total monthly cost is storage + requests + retrieval + network transfer + replication + minimum-duration/metadata charges; initial migration also incurs source-side transfer and request charges where applicable.

## Provider comparison

| Provider / tier | Storage rate per month | Reads and transfer | Retention and access |
| --- | ---: | --- | --- |
| Backblaze B2 | $6.95/decimal TB | Egress up to 3x average monthly stored bytes included, then $0.01/GB (qualifying partners exempt); ordinary A/B/C calls free, class D separately metered | Immediate access, no minimum retention charge; Object Lock available |
| Cloudflare R2 Standard | $0.015/decimal GB | No retrieval or direct egress fee; $4.50/million class A, $0.36/million class B | Immediate access, no minimum duration; bucket locks |
| Cloudflare R2 Infrequent Access | $0.010/decimal GB | $0.01/GB retrieval, $9/million class A, $0.90/million class B; no direct egress fee | Immediate access, 30-day minimum; bucket locks |
| AWS S3 Glacier Deep Archive | Starting $0.00099/GiB (AWS labels this GB) | Restore request, retrieval, temporary Standard copy, and internet transfer charges; standard restore typically within 12 hours, bulk within 48 hours | 180-day minimum; Object Lock available; not directly downloadable until restored |
| Google Cloud Storage Archive (Iowa) | Approx. $0.0012/GiB (730-hour month) | $0.05/GiB retrieval plus operation and network charges | Online reads, 365-day minimum; Bucket Lock available |

B2, R2, and the AWS multi-AZ archive class are designed for eleven-nines annual object durability; this is a design target, not an independent guarantee of preservation, availability, or protection against account loss. Google Archive is also designed for long-lived durable storage. Retention controls differ: review the exact lock mode, version behavior, and administrator bypass rights before relying on them.

## Illustrative monthly storage-only costs

These examples assume a constant full copy for a month, no discounts/free allowances, and exclude all non-storage components. They are scenarios, not observed archive sizes.

| Tier | 1 TB | 10 TB | 50 TB |
| --- | ---: | ---: | ---: |
| B2 | $6.95 | $69.50 | $347.50 |
| R2 Standard | $15.00 | $150.00 | $750.00 |
| R2 Infrequent Access | $10.00 | $100.00 | $500.00 |
| S3 Glacier Deep Archive | $0.92 | $9.22 | $46.10 |
| GCS Archive | $1.12 | $11.18 | $55.88 |

Example: a 10 TB B2 copy downloaded once during a month with 10 TB average storage remains within the 30 TB included egress. At 40 TB downloaded, the excess 10 TB adds $100 (before partner exemptions). R2 Standard costs $150 plus requests regardless of direct egress; R2 IA costs $100 plus $100 for one complete 10 TB read plus requests. R2 Standard's monthly free allowance covers 10 GB, one million class A, and ten million class B operations; IA has no free allowance. R2 rounds billed units up. GCS Archive's 10 TB full read adds about $465.66 in retrieval alone, before network and operations. Glacier Deep Archive adds 40 KiB per archived object (8 KiB billed at Standard and 32 KiB at Deep Archive), so numerous small manifests can materially affect the bill. Keep manifests accessible in a hot tier and budget their separate storage.

A two-provider 10 TB B2 + R2 Standard mirror costs about $219.50/month ($2,634/year) in storage alone. B2 + Glacier Deep Archive is approximately $78.72/month ($944.64/year, using the unrounded monthly sum), plus archive metadata, requests, and restore/transfer charges. Recalculate with actual inventory and provider-specific region rates before provisioning.

## Import selection estimate

The authenticated range selector's resolved source-object plan includes a `recurring_storage_cost` report. It sums the exact listed compressed bytes of the deduplicated, reset-qualified physical objects in the plan, including full intersecting batches. Missing ranges remain explicit and are not priced. The report shows the rate date, USD per billing unit per month, billing unit in bytes, and monthly and annual storage-only amounts for each provider above. Each scenario assumes one additional complete copy at constant capacity; annual costs use twelve unrounded monthly amounts. Values are rounded to six decimal places for display, so very small nonzero costs may display as zero.

These are illustrative gross storage rates, not live quotes or total bills. The gross estimate does not deduct previously stored copies or free allowances, or price metadata, manifests, requests, retrieval, transfer, replication, minimum-duration charges, growth, taxes, or billing rounding. No import, download, or provider request is made by the estimate. Recheck the dated rates before provisioning.

To calculate incremental storage for the intended destination, set the administrator service's `TESTNET_ARCHIVE_RETAINED_OBJECT_CATALOG` to a fresh server-side timestamp catalog generated by `tools/publish/publish-import-timestamps.py` from that destination's audited archive. The resolution response retains the gross `recurring_storage_cost` and complete object list, and adds `incremental_storage` (retained and incremental counts and bytes) and `incremental_recurring_storage_cost` (same provider rates applied only to unmatched objects). Without a configured catalog, retention is unknown and the incremental figure conservatively equals gross. An unreadable or invalid configured catalog returns 503. A valid empty catalog means no known retained objects. See [incremental compressed storage](compressed-storage-estimate.md#incremental-compressed-storage) for matching and freshness limitations. Never treat imported ledger coverage alone as retained physical objects.

## Recommendation and acceptance checks

Start with B2 as the economical hot preservation copy, plus an independently administered cold S3 Glacier Deep Archive copy if recovery measured in hours is acceptable. Prefer R2 Standard for the second copy when immediate public downloads or sustained high egress are important. GCS Archive is an alternative cold copy when online access without a restore job is required, but repeated reads are expensive. A single provider or the original public Galexie source alone is not sufficient for long-term preservation.

Before adoption:

- Verify the complete artifact and manifest SHA-256 independently after upload and after a sample restore; retain pins outside both storage accounts.
- Preserve reset date, relative source key, original metadata, and immutable manifest bytes. Do not treat ETags or provider checksums as independent consensus evidence.
- Separate upload, read, and retention-administration permissions; use separate accounts and credentials for the independent copy. Enable retention protections after a small pilot, and keep the public serving path read-only.
- Test a full reset restore, including the manifests, to a clean local directory; measure restore time, billable requests, egress, and actual bytes. Repeat periodically. Set billing alerts and reserve funds for a full recovery; alerts are not hard spending limits.
- Confirm provider terms, regions, quotas, billing continuity, and the exact object-lock behavior. Never expire the only verified copy. Do not add credentials or actual backups to Git.

This is a research decision aid only; no bucket was provisioned and no live billing or restore test was performed.

## Primary sources

- [Stellar Galexie data lake format](https://developers.stellar.org/docs/data/indexers/build-your-own/galexie/data-lake-format)
- [Backblaze B2 pricing](https://www.backblaze.com/cloud-storage/pricing), [durability and availability](https://www.backblaze.com/docs/cloud-storage-resiliency-durability-and-availability), [Object Lock](https://help.backblaze.com/hc/en-us/articles/360052973274-Object-Lock-FAQs)
- [Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/), [durability](https://developers.cloudflare.com/r2/reference/durability/), [bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/)
- [AWS S3 pricing](https://aws.amazon.com/s3/pricing/), [Glacier classes](https://aws.amazon.com/s3/storage-classes/glacier/), [storage class details](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-class-intro.html), [restore options](https://docs.aws.amazon.com/AmazonS3/latest/userguide/restoring-objects-retrieval-options.html), [Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html)
- [Google Cloud Storage pricing](https://cloud.google.com/storage/pricing), [storage classes](https://docs.cloud.google.com/storage/docs/storage-classes), [Bucket Lock](https://docs.cloud.google.com/storage/docs/bucket-lock)
