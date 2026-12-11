# Storage quotas and billing alerts

Set a retained-byte limit and a monthly USD budget separately for each archive
destination, including mirrors. Choose values from the dated storage inventory,
the selected provider's current rate, and a funded recovery allowance; do not
assume that the illustrative research rates are production quotes.

## Enforce capacity before publication

Use the quota wrapper around the configured storage adapter for every writer.
For example, the following is a hypothetical 1 TB limit, not a production
allocation:

```python
from tools.object_storage import copy_objects
from tools.storage_quota import QuotaObjectStorage

# destination and source are already configured ObjectStorage adapters.
limited = QuotaObjectStorage(destination, max_bytes=1_000_000_000_000)
copy_objects(source, limited, keys)
```

The wrapper lists the complete destination namespace, stages at most the
remaining quota (plus one byte to detect overflow), and refuses publication
when the incoming object would exceed it. An exact fit is allowed. Existing
keys remain immutable; no data is deleted to meet a limit. Listing failures
block writes. Staging needs independent local disk capacity.

The application cap is a logical retained-byte limit, not a distributed
reservation service. Use one exclusive writer instance, or serialize *all*
writers with an external lock and require complete, up-to-date listings.
Never rely on it for concurrent independent hosts or direct provider writes.
Configure a provider-enforced storage quota when available. Object versions,
incomplete multipart uploads, temporary files, and other billed storage may
not appear in the adapter listing.

## Monitor capacity and cost

Run the read-only check from an operator-controlled persistent host, using
the existing SDK credential chain for S3 and listing-only permissions:

```sh
python tools/storage/alerts.py --bucket archive-bucket --prefix testnet \
  --endpoint-url https://s3.example.com --max-bytes 1000000000000 \
  --monthly-budget-usd 10.00 --monthly-usd-per-gb 0.00695
```

For local storage replace the bucket, prefix, and endpoint options with
`--local-root /path/to/archive`. The values are examples; set separate limits
for each copy. The command outputs JSON and alerts on stderr. Schedule it
hourly with the host's scheduler and route nonzero exit status to the
operator's monitored alert destination. To email new alert conditions, set
`ARCHIVE_ADMIN_NOTIFICATION_EMAIL` in the scheduler's private environment or
pass `--recipient`; delivery uses the local sendmail-compatible relay and
private deduplication state. See the
[administrator notification runbook](../administrator/notifications.md).
Exit 0 means all observed metrics are below warning thresholds, 1 means at
least one threshold was reached, and 2 means assessment or delivery failed
(including invalid configuration or listing failure). Treat failed and
missing scheduled runs as alerts too.

Warnings default to 80% of each limit (override with
`--warning-percent`); critical alerts occur at 100% or above. Cost estimates
use decimal GB and exact arithmetic before rounding upward for display.
The estimate prices current listed capacity for a constant month, not the
actual bill. Optionally supply a fresh provider-reported month-to-date USD
charge with `--month-to-date-usd`; it receives its own threshold check.
A missing supplied charge is reported as unknown, never zero.

## Enable provider-native billing notifications

Before production uploads, the billing administrator must configure the
provider's account or project billing alerts independently of this script:

1. Select the archive account/project (include associated requests, egress,
   versions, replication, and restore charges). Set the monthly monetary
   budget and actual-spend notifications at 80% and 100%; also enable
   forecast notifications where available.
2. Configure a monitored billing email or incident notification destination,
   and confirm subscription/verification. For AWS use AWS Budgets; for
   Cloudflare use available billing/usage notifications; for Backblaze use
   account caps and alerts where available. Verify current provider support
   and limitations rather than assuming identical capabilities.
3. Record the chosen limit, billing scope, notification destination owner,
   and last verified delivery in the operator's private runbook. Test delivery
   using the provider's notification test or a deliberately low pilot
   threshold, then restore the approved settings.
4. On warnings, review capacity and provider usage; on critical alerts, pause
   discretionary new writes and investigate. Preserve existing verified
   copies and reserve recovery funds. Never automatically delete the only
   retained history or disable required integrity checks to save money.

Billing notifications can be delayed and are not hard spending caps.
Use native quotas where available and retain the application quota as a
separate safeguard. The repository does not provision a live account,
configure a billing recipient, or claim that provider notifications are
already enabled. No credentials or billing account identifiers belong in Git.


For provider-reported network transfer and costs outside retained storage,
use the read-only [operating-cost monitor](../operating-cost-monitoring.md).
Keep provider-native billing notifications enabled; a repository report is
not a hard spending cap or a substitute for the provider's billing system.

## Monitor object-storage growth and forecast quota exhaustion

The one-shot capacity and billing check reports current usage. Add `--state` to
retain a private history and calculate the observed growth rate and projected
time to the configured retained-byte quota:

```sh
python tools/storage/alerts.py --bucket archive-bucket --prefix testnet \
  --endpoint-url https://s3.example.com --max-bytes 1000000000000 \
  --monthly-budget-usd 10.00 --monthly-usd-per-gb 0.00695 \
  --state "${XDG_STATE_HOME:-$HOME/.local/state}/testnet-archive/storage-growth.json" \
  --growth-window-hours 24 --growth-warning-days 30 --growth-critical-days 7
```

For local storage, replace the bucket, prefix, and endpoint options with
`--local-root /path/to/archive`. Keep the state file outside the local storage
root. It contains only observation timestamps and aggregate retained-byte
counts; it never records object keys, object contents, provider endpoints,
bucket names, or credentials. Updates are serialized, written atomically with
mode `0600`, and retain at most one sample per hour for 90 days. The monitor
fails closed on corrupt state, clock rollback, or overlapping runs. A failed
object listing does not advance the history.

Growth is withheld until a complete observation window is available (24 hours
by default). The report includes net bytes and percentage growth, normalized
bytes per day, and a linear estimate of days until the configured quota. A
warning is raised when projected exhaustion is within 30 days, and a critical
alert within 7 days; configure both horizons for the operating environment.
Percentage growth is unknown when the baseline is zero. Flat or declining
usage does not produce an exhaustion forecast. This is a trend estimate, not a
provider guarantee, and it only covers objects visible in the complete listing.

Omitting `--state` preserves the original one-shot capacity and billing check
without a growth forecast. For unattended hourly sampling on a persistent
Linux host, use the
[object-storage monitoring systemd unit](../../deploy/systemd/README.md#object-storage-growth-and-quota-monitoring).
