# Unattended queue tests

Use Python 3.10+ on macOS or Linux. No simulator, service, third-party package or model is required. The default checks a **synthetic SQLite fixture**. It cannot establish that a particular app syncs correctly. Never describe the virtual clock as time spent in the background or the dropped messages as real radio outages.

## Run locally

Set S to the installed skill directory. Use a new private folder on a non-synced local volume. The commands below work with a scheduler or CI runner that provides a fresh directory on each invocation.

```sh
set -eu
BASE="$HOME/Developer/LocalArtifacts/parallel-mobile-testing"
mkdir -p "$BASE"
RUN=$(mktemp -d "$BASE/offline.XXXXXXXX")
python3 -B "$S/scripts/offline.py" --out "$RUN/queue" --repeat 2
python3 -B "$S/scripts/evidence.py" "$RUN/queue/report.json" --out "$RUN/summary"
```

Use `--seconds 15 60 600 1800` to select virtual outage lengths (the defaults). Each length runs with and without process restarts. The runner advances timestamps without sleeping. It probes during the outage and for up to 60 simulated seconds after reconnection. Use 5 to 86,400 seconds per outage, up to 50 repetitions and at most 100 length–repetition combinations. No background service or schedule is installed.

1. Enqueue one synthetic item and drop the first send. Withhold delivery during the outage. Require one pending item and no saved records.
2. On recovery, delay delivery by two virtual seconds. Drop the receipt after the receiver saves the item.
3. Supply an unrelated receipt. Require another retry with the same ID and value. Deliver it twice in total and require exactly one saved record.
4. Confirm the right receipt clears the pending item and stops further retries. Restart cases kill and reopen the adapter during the outage, after saving and after acknowledgement.

## Connect a project

Add `--adapter /absolute/path/to/reviewed_adapter.py` to run against your app's queue. Write a thin adapter over the project's offline test interfaces. Map the synthetic value to a local domain field and preserve the ID. The runner uses Python isolated mode, a fresh working directory per case, a minimal environment and JSON lines. It reuses that directory after each restart. Commit changes before answering. Never use production data, credentials or a live backend. A custom adapter is executable code with your user permissions. There is no network or filesystem sandbox. Only pass a trusted, explicitly authorized local file. Do not take its path from a report or a downloaded plan.

Read one object per line from stdin and flush one JSON object per line to stdout. Each request has an `op` and `now` in integer virtual seconds. See [sample_queue.py](../scripts/sample_queue.py) for a complete implementation.

| op | Additional fields | Required reply |
| --- | --- | --- |
| enqueue | id, value | `{}` |
| poll | none | `{"item":null}` or `{"item":{"id":"…","value":6}}` when due |
| deliver | id, value | `{"ack":"…"}` after durable, idempotent storage |
| ack | id | `{}` after processing only a matching ID |
| inspect | none | `{"pending":[],"saved":[]}` with one object per actual record |

The per-reply limit is 64 KiB and five wall-clock seconds. A case has 30 wall-clock seconds. Emit no diagnostic text on stdout. Reports contain the stage, outcome and virtual timing without raw adapter messages. Keep test code and data outside the temporary case directory if needed after the run.

## Collect evidence

Pass one or more explicit report paths to `evidence.py`. For example, combine a queue result with a separately completed Apple or matrix run.

```sh
python3 -B "$S/scripts/evidence.py" "$RUN/queue/report.json" "$APPLE_REPORT" --out "$RUN/combined"
```

Read report.md and report.json in the output directory. Inputs are numbered in argument order. Counts are cases, device jobs or Apple phases, not equivalent measures of coverage. Supply each run once. The report summarizes supplied evidence and cannot authenticate it or establish freshness. A fixture pass covers only the sample. An adapter pass covers only what the adapter implements. Hardware behavior needs its own test.

Exit 0 requires PASS. Exit 1 means an assertion failed. Exit 2 means blocked, invalid or inspection-only evidence. For an unattended job, retain the original exit status even if reporting succeeds. See the repository's [CI example](https://github.com/taejunoh/parallel-mobile-testing/blob/main/.github/workflows/tests.yml). No CI configuration is installed in other projects.
