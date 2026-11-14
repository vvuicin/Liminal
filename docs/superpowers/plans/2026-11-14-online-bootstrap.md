# Online First-Run Bootstrap Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a fresh online Docker Compose installation automatically create a usable CCP-backed Liminal database while allowing optional Anoik static enrichment to fail safely.

**Architecture:** Add a focused backend bootstrap module that detects the CCP foundation, fetches versioned source archives with provenance, imports the required CCP system/type data, and separately attempts Anoik enrichment. A one-shot Compose service runs migrations and bootstrap before the backend and worker start; readiness distinguishes unavailable static data from an empty list.

**Tech Stack:** Python 3.12, PostgreSQL/psycopg2, Alembic, Docker Compose, pytest, Python standard-library HTTP client.

**Spec:** `docs/superpowers/specs/2026-11-14-online-bootstrap-design.md`

## Global Constraints

- Preserve the existing J-space-only, provenance, privacy, and atomic-import rules in `AGENTS.md` and `EVE_INTEL_SPEC.md`.
- CCP SDE data is mandatory; Anoik permanent-static enrichment is optional and must not block startup.
- Do not overwrite valid existing CCP foundation data on ordinary restart.
- Do not push or configure a remote repository.
- Use temporary files only for downloads; never write archives into the repository or PostgreSQL volume.

## Review Focus

- Missing or unreachable Anoik must start the API and worker with static information marked unavailable; covered in Task 2 integration tests.
- Missing or malformed CCP input must prevent readiness and leave no partial CCP import; covered in Task 2 failure tests.
- A valid pre-existing CCP foundation must suppress required-source downloads and data replacement; covered in Task 1 idempotency tests.
- Concurrent bootstrap attempts must serialize before checking/importing reference data; covered in Task 1 advisory-lock tests.
- API clients must distinguish unavailable static data from a known system with no static values; covered in Task 3 route tests.

---

### Task 1: Foundation and source-fetch bootstrap module

**Files:**
- Create: `backend/app/bootstrap/__init__.py`
- Create: `backend/app/bootstrap/first_run.py`
- Create: `backend/tests/test_first_run_bootstrap.py`
- Modify: `backend/app/core/config.py`

**Interfaces:**
- Produces: `BootstrapSettings`, `fetch_ccp_sde`, `fetch_anoik`, `ccp_foundation_ready`, and `bootstrap_database(settings)` for the Compose entrypoint.
- Consumes: existing CCP SDE parsers/importers and PostgreSQL connection configuration.

- [ ] **Step 1: Write failing tests for CCP build parsing and ready-foundation detection**

```python
def test_parse_ccp_build_number_reads_sde_record():
    assert parse_ccp_build_number('{"_key":"sde","_value":3698585}\n') == "3698585"

def test_ccp_foundation_ready_requires_systems_provenance_and_types(connection):
    assert not ccp_foundation_ready(connection)
```

- [ ] **Step 2: Run tests to verify they fail because the bootstrap module does not exist**

Run: `cd backend && pytest tests/test_first_run_bootstrap.py -v`
Expected: FAIL with missing-module or missing-symbol errors.

- [ ] **Step 3: Implement the minimal parsing, readiness, configuration, and advisory-lock interfaces**

Implement `BootstrapSettings` from environment variables; `ccp_foundation_ready(connection) -> bool` must require exactly the valid CCP system/provenance/type foundation described by the spec. Use PostgreSQL advisory locking around bootstrap decisions.

- [ ] **Step 4: Run the focused tests to verify they pass**

Run: `cd backend && pytest tests/test_first_run_bootstrap.py -v`
Expected: PASS.

- [ ] **Step 5: Write failing tests for versioned downloads and captured HTTP provenance**

```python
def test_fetch_ccp_sde_resolves_build_archive_and_metadata(tmp_path, http_transport):
    artifact = fetch_ccp_sde(settings, tmp_path, http_transport)
    assert artifact.version == "3698585"
    assert artifact.etag == '"sde-etag"'
    assert artifact.path.exists()
```

- [ ] **Step 6: Run the focused test to verify it fails for the missing fetch implementation**

Run: `cd backend && pytest tests/test_first_run_bootstrap.py::test_fetch_ccp_sde_resolves_build_archive_and_metadata -v`
Expected: FAIL because `fetch_ccp_sde` is absent or incomplete.

- [ ] **Step 7: Implement bounded HTTP downloads using the standard library**

Resolve the CCP build from `latest.jsonl`, download the matching `jsonl` ZIP, capture response URL/ETag/Last-Modified/time/hash, and always write into the caller-provided temporary directory. Make source URLs, timeout, and retry limit configurable.

- [ ] **Step 8: Run focused tests to verify they pass**

Run: `cd backend && pytest tests/test_first_run_bootstrap.py -v`
Expected: PASS.

- [ ] **Step 9: Commit Task 1**

```bash
git add backend/app/bootstrap backend/app/core/config.py backend/tests/test_first_run_bootstrap.py
git commit -m "feat: add CCP bootstrap foundation"
```

### Task 2: Required CCP import and optional Anoik enrichment

**Files:**
- Modify: `backend/app/bootstrap/first_run.py`
- Modify: `backend/app/importers/wormhole_reference.py`
- Modify: `backend/app/cli/import_wormhole_systems.py`
- Test: `backend/tests/test_first_run_bootstrap.py`
- Test: `backend/tests/test_wormhole_reference.py`

**Interfaces:**
- Consumes: Task 1 `bootstrap_database(settings)` and fetched source artifacts.
- Produces: a CCP-only import path plus `attempt_anoik_enrichment(...) -> EnrichmentResult` that reports success or unavailable without raising for expected Anoik failures.

- [ ] **Step 1: Write failing tests for CCP-only import and non-fatal Anoik failure**

```python
def test_bootstrap_imports_ccp_and_types_when_anoik_is_unavailable(...):
    result = bootstrap_database(settings)
    assert result.ccp_ready
    assert result.anoik_status == "unavailable"

def test_ccp_download_failure_raises_and_does_not_mark_foundation_ready(...):
    with pytest.raises(BootstrapError):
        bootstrap_database(settings)
```

- [ ] **Step 2: Run the focused tests to verify they fail for the missing split import behavior**

Run: `cd backend && pytest tests/test_first_run_bootstrap.py tests/test_wormhole_reference.py -v`
Expected: FAIL because CCP-only import and non-fatal enrichment are not implemented.

- [ ] **Step 3: Split the existing reference importer into required CCP foundation and optional Anoik enrichment operations**

Keep validation and each write transaction atomic. A successful CCP foundation import is committed before attempting Anoik. An Anoik network, parse, or validation error is converted to an unavailable result with safe logs; a CCP error remains fatal. Import type classifications only after CCP foundation succeeds.

- [ ] **Step 4: Run focused tests to verify they pass**

Run: `cd backend && pytest tests/test_first_run_bootstrap.py tests/test_wormhole_reference.py -v`
Expected: PASS.

- [ ] **Step 5: Commit Task 2**

```bash
git add backend/app/bootstrap backend/app/importers/wormhole_reference.py backend/app/cli/import_wormhole_systems.py backend/tests
git commit -m "feat: tolerate unavailable static enrichment"
```

### Task 3: Compose startup gating, API availability state, and operations guide

**Files:**
- Modify: `docker-compose.yml`
- Modify: `backend/Dockerfile`
- Modify: `backend/app/api/routes/systems.py`
- Modify: `README.md`
- Modify: `.env.example`
- Test: `backend/tests/test_systems_api_database.py`
- Test: `backend/tests/test_first_run_bootstrap.py`

**Interfaces:**
- Consumes: Task 2 bootstrap CLI/result and enrichment availability state.
- Produces: a `bootstrap` one-shot Compose service and API response field that reports static-data availability.

- [ ] **Step 1: Write failing API and Compose-configuration tests**

```python
def test_system_report_marks_permanent_statics_unavailable_when_not_enriched(...):
    response = client.get("/api/v1/systems/J123456")
    assert response.json()["permanent_statics"] == {"status": "unavailable", "values": []}

def test_compose_gates_backend_and_worker_on_bootstrap_success():
    compose = yaml.safe_load(Path("../docker-compose.yml").read_text())
    assert compose["services"]["backend"]["depends_on"]["bootstrap"]["condition"] == "service_completed_successfully"
```

- [ ] **Step 2: Run tests to verify they fail before startup and API changes**

Run: `cd backend && pytest tests/test_systems_api_database.py tests/test_first_run_bootstrap.py -v`
Expected: FAIL because the readiness state and bootstrap Compose service are absent.

- [ ] **Step 3: Implement gated Compose startup and explicit static availability in the System Intelligence response**

Add a one-shot bootstrap service that runs migrations and the bootstrap command. Gate backend and worker on its successful completion. Remove duplicate migration ownership from backend startup. Keep an established database startable when Anoik enrichment fails. Document first run, recovery, and database-backup limits.

- [ ] **Step 4: Run focused tests to verify they pass**

Run: `cd backend && pytest tests/test_systems_api_database.py tests/test_first_run_bootstrap.py -v`
Expected: PASS.

- [ ] **Step 5: Run the full backend suite and Compose configuration validation**

Run: `cd backend && pytest && cd .. && docker compose config`
Expected: all tests pass and Compose configuration renders without errors.

- [ ] **Step 6: Commit Task 3**

```bash
git add docker-compose.yml backend/Dockerfile backend/app/api/routes/systems.py README.md .env.example backend/tests
git commit -m "feat: bootstrap fresh online installations"
```

## Plan self-review

- Spec coverage: Tasks 1–3 respectively cover readiness/fetching, CCP-required versus Anoik-optional import semantics, and startup/API/documentation behavior.
- Interface consistency: Task 1 owns bootstrap entrypoints; Task 2 extends them with result status; Task 3 consumes the defined status for Compose and API output.
- Review focus: each listed failure mode maps to a named test task.
- Proportion: three independently testable tasks match the three changed boundaries without duplicating code implementation details.
