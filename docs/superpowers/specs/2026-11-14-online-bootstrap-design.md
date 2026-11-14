# Online first-run database bootstrap

## Intent

A person who clones or installs Liminal on a new, internet-connected machine
should be able to start the application with Docker Compose and receive a
usable database without separately finding, downloading, or importing EVE
reference files. Existing installations must remain intact on ordinary
restarts.

## Goals

- Create the PostgreSQL database and apply Alembic migrations automatically.
- On an empty database only, download the current CCP JSON Lines SDE, capture
  its version and HTTP provenance, and import the complete J-space reference
  data and type classifications.
- Attempt the supplemental Anoik static-reference import, but never make its
  availability a condition for a usable installation.
- Start the backend and worker only after the reference database is ready.
- Make repeated starts idempotent and safe: do not re-download or replace
  reference rows merely because a container restarted.
- Report a clear failure and preserve the database if a required CCP download
  or validation fails; report, but tolerate, an Anoik enrichment failure.

## Non-goals

- Restore operational combat history, user data, or a database backup from a
  previous machine.
- Automatically update static-reference data after first installation.
- Add production secret management, remote deployment, or an offline installer.
- Alter application scoring, ingestion, or public API behavior.

## Approaches considered

1. **Dedicated one-time Compose bootstrap service (chosen).** A service runs
   migrations, performs the validated reference import if it is missing, writes
   a readiness marker, and exits successfully. Backend and worker wait for it.
   This keeps installation separate from ongoing jobs and makes the dependency
   explicit.
2. **Make the worker initialize data.** It would mix a first-run installer with
   recurring ingestion and allow startup races against incomplete reference
   data, so it does not fit the current worker responsibilities.
3. **Ship a database image/snapshot.** It would avoid the download but becomes
   stale, grows the release substantially, and complicates source provenance.

## Design

### Bootstrap service

Add a `bootstrap` Compose service built from the existing backend image. It
waits for PostgreSQL health, executes `alembic upgrade head`, and runs a new
Python bootstrap command. The backend and worker depend on successful
completion of this service; they no longer independently own migration timing.

The bootstrap command acquires a PostgreSQL advisory lock so only one process
can perform the first-run check. It verifies whether the required CCP
foundation exists: all 2,604 J-space systems, CCP reference-import provenance,
and non-empty type classifications. If it does, it does not replace that
foundation on an ordinary restart.

On an uninitialized database, it downloads into a temporary directory, never
into the repository or PostgreSQL volume. It obtains the current SDE build
number from CCP's `latest.jsonl`, downloads the matching JSON Lines SDE ZIP,
and records the resolved URL, ETag, Last-Modified header, SHA-256 hash, and
retrieval time. It imports the CCP J-space reference foundation and the type
classifications before attempting any supplementary source.

After that successful foundation import, the bootstrap separately downloads
and validates Anoik's versioned static JSON. If successful, it atomically
enriches systems with permanent-static data and records provenance. If that
request, validation, or import fails, it retains the valid CCP foundation,
logs a warning, and exits successfully. Systems then have an empty static list
and the API reports permanent statics as unavailable rather than unknown or
absent. Temporary files are removed whether each import succeeds or fails.

### Failure behavior

The service exits non-zero for unavailable CCP sources, malformed required
payloads, required-data validation failure, or database errors. Because the
foundation importer is atomic, an incomplete CCP snapshot is not published.
Compose will not start backend or worker under `docker compose up` in these
cases. Anoik failure is explicitly non-fatal: backend and worker start with
the CCP foundation, and logs record that permanent-static information is
unavailable. A later `docker compose up` retries only the missing enrichment.

### Configuration

Expose defaultable environment variables for the CCP metadata URL, CCP archive
base URL, Anoik URL, HTTP timeout, and retry limit. Defaults target the public
online sources. Operators can override them for a mirror or test fixture, but
there is no offline mode in this change.

### Documentation and tests

Update the README with a first-run flow, expected initial-download duration,
success/failure checks, and a reminder that a new installation is not a
restore of prior operational data. Add unit tests for empty-versus-ready
database detection, CCP build metadata parsing, download provenance, idempotent
behavior, Anoik failure tolerance, and failure cleanup. Add Compose/startup
tests using mocked downloads and a real PostgreSQL database.

## Acceptance criteria

On a clean Docker volume with internet access, `docker compose up --build`
creates the schema, imports valid CCP reference data and type classifications,
then starts the API and worker. When available, it also imports Anoik
permanent-static data. On a subsequent restart, the bootstrap exits without
changing valid imported data, except that it may retry a previously missing
Anoik enrichment. If CCP is unreachable or invalid, backend and worker do not
start and the previously valid database remains usable. If Anoik is unreachable
or invalid, the application starts and System Intelligence reports that
permanent static information is unavailable.

## Decisions made for this change

- Automatic data refreshes are deliberately out of scope; first-run readiness
  and provenance are the priority. The only restart retry is an enrichment
  that has never completed.
- The bootstrap is online-only, as requested.
- The existing importer remains the sole authority for validation and atomic
  writes; the bootstrap only fetches and orchestrates it. The CCP importer is
  split from the supplemental Anoik importer so the latter cannot roll back or
  block the required foundation.
