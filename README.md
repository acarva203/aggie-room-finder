# Aggie Room Finder
[Find empty classrooms at UC Davis](https://aggie-room-finder.vercel.app/) for studying, group projects and club meetings.

## Run locally

Standalone classroom search for UC Davis. Run with Python 3.12 installed.

    cd open-rooms
    python server.py

Open http://127.0.0.1:8000 in a browser. Use PORT to change the port. This is a local development server. No Vercel app, account, API key or database is needed.

Choose one or several buildings, a date and a time range, then check availability. No building selection searches all supported buildings. Search text narrows the checkbox list. Checkboxes filter the rooms. Changing the date or time returns to the directory until you check again.

The visible directory starts preloading matching building schedules after 300 ms. Preloading skips offline, data saver and 2G connections when the browser reports them. A search uses completed schedules and joins requests already in progress. The tab keeps up to 90 daily schedules by date and building. Changing the time can reuse a full day until the original five-minute deadline in `X-Schedule-Expires`. Failed lookups are never cached.

Results appear as each building responds. Searches check up to five buildings at once, starting with the most matching classrooms. The browser allows six seconds per request and fifteen seconds for the full search. Missing schedules are excluded. Retry a partial search to check again.

## Data

- The [Registrar](https://registrar.ucdavis.edu/faculty-staff/classroom/ga) provides room names, capacity, seating and official links. With curl installed, to refresh public/rooms.json, install beautifulsoup4 and run python catalog.py from this folder. Check the building code mapping against the CES form when adding buildings.
- [CES single date search](https://ces.ucdavis.edu/search-single) provides schedules. Each Python process requests up to five building schedules at a time, accepts gzip compression, and caches results for five minutes. Times are Pacific, starting at 5 AM, in 15-minute increments. Every slot from start up to but excluding end must be marked white. Access and actual occupancy are not guaranteed.
- Rooms without a match are excluded from availability and counted separately. Cruess Hall, Edwards Family Athletics Center and Shields lack a mapped CES building. TLC 1211 was also absent from the tested schedule. Coverage can change by date. This relies on public HTML, so changes to the CES grid may require parser updates.
- Run `python -m unittest` to test the parser and cache headers. Run `node --test test_schedules.mjs` with Node 22 or newer to check preloading, cancellation, expiry and retries. Both suites run offline.

## Deployment

Vercel builds the `aggie-room-finder` project from this repository. Push to `main` to deploy to production. The project root contains `vercel.json`, which serves static files from `public/` and runs the schedule endpoint at `/api/schedule`.

The schedule function runs in Northern California (`sfo1`) to reduce network latency to UC Davis. When timing a full search, use a date that has not been queried recently and check all 29 supported buildings for successful responses. The remaining three buildings have directory entries only.

## Search and directory pages

After updating rooms.json, run `python directory.py` and commit both generated files in public/. The static HTML and Markdown pages do not contain live availability. Update canonical URLs, llms.txt, robots.txt, sitemap.xml and directory.py together if the production domain changes.

The public indexnow.txt file verifies the production host for IndexNow. Include its absolute URL as keyLocation when notifying IndexNow of changes.

## Classroom photos

The optional photos field in public/rooms.json contains image links from the corresponding UC Davis Registrar room page. The gallery requests one image at a time after a visitor opens Photos. The catalog refresh preserves links by Registrar URL. When adding or changing pictures, check the official room page, update the photos array and run `python directory.py` to refresh the building directory.
