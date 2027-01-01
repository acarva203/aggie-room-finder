# Aggie Room Finder
[Find empty classrooms at UC Davis](https://aggie-room-finder.vercel.app/) for studying, group projects and club meetings.

## Run locally

Run the UC Davis room search with [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the locked dependencies.

    cd aggie-room-finder
    uv run python server.py

Open http://127.0.0.1:8000 in a browser. Use PORT to change the port. This is a local development server. No Vercel app, account, API key or database is needed.

Choose one or several buildings, a date and a time range, then check availability. No building selection searches all supported buildings. Search text narrows the checkbox list. Checkboxes filter the rooms. Changing the date or time returns to the directory until you check again.

The visible directory immediately requests one campus-wide snapshot for today. It waits 300 ms for edits to a future date to settle. Campus-wide searches for the next seven days use one snapshot per chosen date. Smaller future searches of up to five buildings and dates beyond that week use individual lookups. Preloading skips offline, data saver and 2G connections when the browser reports them. Searches join matching requests in progress. The tab keeps up to 256 daily schedules by date and building, each with its original deadline in `X-Schedule-Expires`. Failed lookups are never cached.

The server retries missing buildings once after a partial campus response. A submitted search can check up to two remaining buildings individually. A failed campus request with more than two buildings pending gets one staggered retry through the dated endpoint, within a 4.7-second campus request budget. Background preloads skip fallback requests. Larger gaps stay unverified until you retry. The browser allows six seconds per individual request and fifteen seconds for the full search. Unverified rooms are excluded.

## Data

- The [Registrar](https://registrar.ucdavis.edu/faculty-staff/classroom/ga) provides room names, capacity, seating and official links. With curl installed, to refresh public/rooms.json, install beautifulsoup4 and run python catalog.py from this folder. Check the building code mapping against the CES form when adding buildings.
- [CES single date search](https://ces.ucdavis.edu/search-single) provides schedules. Each Python process requests up to five building schedules at a time, accepts gzip compression, and caches results for up to five minutes for today and up to 24 hours for future dates. Times are Pacific, starting at 5 AM, in 15-minute increments. Every slot from start up to but excluding end must be marked white. Access and actual occupancy are not guaranteed.
- Rooms without a match are excluded from availability and counted separately. Cruess Hall, Edwards Family Athletics Center and Shields lack a mapped CES building. TLC 1211 was also absent from the tested schedule. Coverage can change by date. This relies on public HTML, so changes to the CES grid may require parser updates.
- Run `uv run python -m unittest` to test the parser and cache headers. Run `node --test test_schedules.mjs` with Node 22 or newer to check preloading, cancellation, expiry and retries. Both suites run offline after installation.

## Deployment

Vercel builds the `aggie-room-finder` project from this repository. Push to `main` to deploy to production. The project root contains `vercel.json`, which serves static files from `public/` and runs `/api/today`, `/api/day?date=YYYY-MM-DD` and `/api/schedule` in Northern California (`sfo1`).

The [refresh workflow](.github/workflows/refresh-today.yml) requests `/api/today` every five minutes. It retries transient HTTP failures up to twice and checks the Pacific date, expiry and all 29 buildings after a successful response. No credentials or checkout are required. Its repository ID check prevents forks from running it against production.

The private [prepare-week schedule](vercel.json) runs daily at 6 a.m. in `America/Los_Angeles` with Vercel's scheduling window. It prepares tomorrow through seven days ahead, one date at a time. Each date checks 29 buildings and retries missing buildings once after a partial response. An incomplete run is reported after all seven dates have been attempted. Use Vercel's Schedules dashboard to inspect or rerun the job.

Vercel Runtime Cache shares complete results across requests and deployments. Local development uses the SDK's in-memory fallback. Today’s schedules expire within five minutes. Future schedules expire 24 hours after collection starts or at the start of the requested date in Pacific time, whichever comes first. This applies to campus snapshots and individual buildings. For example, a schedule collected at 6 a.m. for tomorrow expires at midnight. The first search for that date after midnight uses the five-minute policy.

The morning job refreshes the next seven dates even if a previous snapshot is still valid, except when it was collected within the last minute. The CDN checks shared storage at least once per five minutes of continuous traffic. The browser checks the selected date and absolute deadline. Reusing a schedule never extends its lifetime.

[Scheduled GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) can run late and are disabled after 60 days of inactivity on a public repository. If needed, re-enable or run the workflow in the repository's Actions tab. A request after expiry rebuilds the snapshot on demand. To measure a visitor's first search, use a new tab and submit as soon as the directory is ready. Check `/api/today` for the date, deadline, and building count.

### Coordinating refreshes

In production, the Python functions use [Vercel Queues](https://vercel.com/docs/queues/python-sdk) in `sfo1` with the built-in Vercel identity. No external database, custom credentials or separate consumer deployment is required.

Requests for the same date can read a fresh, complete schedule in parallel. If a refresh is due, the server takes the local lock for that date and checks the cache again before contacting the queue. A search can still use a valid forecast while the morning job prepares its replacement. Individual building lookups also use the full-day snapshot when available. Reads always preserve the original expiry.

On a miss, scheduled and interactive requests share a queue key for the current refresh. Today and future dates have separate topic names so a forecast never blocks the first refresh after Pacific midnight. After publishing a complete schedule, the worker records its check time separately for eight days. That timestamp gives the next refresh a distinct key after the schedule expires. It never extends the lifetime of availability data.

The queue deduplicates messages for their 60-second retention period. Requests poll as one consumer group. Only the holder of the 15-second delivery lease rechecks and rebuilds the schedule. Other processes reuse a still-valid copy or briefly wait for the result. Successful publication acknowledges the message. A failed worker leaves the message eligible for redelivery. A worker that has lost its lease discards its result.

A separate three-second recovery entry lets waiting requests share any verified rows after a partial refresh. It never replaces the full snapshot. If coordination is unavailable, the server returns available verified data or a retryable failure. It does not start independent full-campus fetches. Local development uses the per-date process locks and in-memory storage. The optional Vercel queue development server can be used for multi-process tests with a shared test cache.

## Search and directory pages

After updating rooms.json, run `python directory.py` and commit both generated files in public/. The static HTML and Markdown pages do not contain live availability. Update canonical URLs, llms.txt, robots.txt, sitemap.xml and directory.py together if the production domain changes.

The public indexnow.txt file verifies the production host for IndexNow. Include its absolute URL as keyLocation when notifying IndexNow of changes.

## Classroom photos

The optional photos field in public/rooms.json contains image links from the corresponding UC Davis Registrar room page. The gallery requests one image at a time after a visitor opens Photos. The catalog refresh preserves links by Registrar URL. When adding or changing pictures, check the official room page, update the photos array and run `python directory.py` to refresh the building directory.
