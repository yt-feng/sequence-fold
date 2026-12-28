# Sequence Fold

A Python build tool for publishing incremental document snapshots. A release reads a list of HTTP resources, applies a project-specific adapter and publishes a verified versioned dataset to an object gateway.

The transport checks public addresses and robots policies, spaces requests per origin, limits response size and keeps a bounded frontier. Robots delays apply after the policy request as well as between documents. Waiting origins release their worker slot. If a delay outlasts the available interval, the adapter receives the unfinished documents for a later build. The adapter defines the initial URLs, folds response metadata into records, proposes related URLs, and serializes the output. A failed build leaves the previous pointer in place. The scheduled publication ledger records only a date and the SHA-256 of the release manifest.

The daily publication cycle starts at 12:00 UTC. Publication is scheduled for 22:37 UTC. Recovery checks follow at 03:37, 05:17 and 09:43 UTC the next day. Each check reads the latest ledger on the default branch. Once a scheduled receipt has been committed in this cycle, subsequent checks skip the build. Manual runs can still publish at any time.

## Usage

Run Python 3.11+ with requests installed. Execute `python3 -m unittest discover` for the offline suite. Use `collect(plan, fold, Client())` with task dictionaries containing a URL. Each task can set a positive integer `max_bytes` for the decoded response. The default is 3,000,000 bytes and the upper bound is 12,000,000 bytes. The separate robots limit stays unchanged. The callback takes a task, resolved URL, HTTP status and response bytes. Return a list of additional task dictionaries or an empty list.

To compare public PDF versions, set `digest_only` to `True` on a task. This mode requires a PDF content type and header. It streams the bounded response into SHA-256 and returns only the 64 ASCII hex bytes to the callback. An unexpected format returns status 415 and an oversized response returns 413. The same request pacing and robots checks apply. The default mode continues to reject PDFs.

For deployment, configure STORE_URL, STORE_TOKEN and ADAPTER_SHA256 as protected secrets. Supply a trusted adapter package with a pinned SHA-256 at `packages/<digest>.zip`. Its adapter.py exports begin(store), consume(task,url,status,bytes), finish(stats), limit and deadline. The gateway must implement GET and PUT with an atomic current marker. Only maintainers should change the adapter pin. No external contributions or user input trigger the publication job. Output paths, adapter, payloads and logs from target websites are not included in the public ledger.
