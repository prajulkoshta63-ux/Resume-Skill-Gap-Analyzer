# Phase 2B — Browse Jobs & Job Application Workflow

## Files modified

- `backend/main.py`
- `backend/tests/test_api.py`
- `frontend/src/App.jsx`
- `frontend/src/App.css`
- `frontend/tests/student-dashboard.spec.js`
- `phase2b_browse_jobs_implementation_report.md` (this report)

No model or migration changes were needed.

The optional `phase2b_browse_jobs_audit.md` was not present in the project root during inspection.

## Backups and SHA256 verification

Timestamped backups were created before editing in `backups_phase2b_20261203_111632`. Each backup's SHA256 was computed and matched its source file at backup time; the backup hashes were rechecked after implementation.

| Original file | Backup file | SHA256 |
|---|---|---|
| `frontend/src/App.jsx` | `frontend__src__App.jsx.backup` | `6638D26594274E43251EEC901257DA6002B65B7A7F5F2520FE926287D4B3BF15` |
| `frontend/src/App.css` | `frontend__src__App.css.backup` | `D4937C88B823C0F4658D8C3528A1D6CE98666A2140815AD58A0AC2B1CCC65F55` |
| `backend/main.py` | `backend__main.py.backup` | `C7C8A22FECF386A2C63D81AAD6EEE408BA8C07EEE729F7861CE97F3E931C6F33` |
| `backend/tests/test_api.py` | `backend__tests__test_api.py.backup` | `9211E5DCD940B93011637D64313FE2C265A5F81CDDDC351D9E74619E3EDAA2CA` |
| `frontend/tests/student-dashboard.spec.js` | `frontend__tests__student-dashboard.spec.js.backup` | `2F314E4FB3DFD05D41B5003D4F3A6CD03E303DFF5549B077A0545A007EB85CAB` |

Full backup directory: `C:\Users\HP\OneDrive\Desktop\Resume-Skill-Gap-Analyzer\backups_phase2b_20261203_111632`.

## API changes

- `GET /api/student/jobs` now includes the approved employer's `company_name` and `created_at`; it returns active jobs only for approved company profiles. `preferred_skills` is returned as `null` because the current job model has no preferred-skills field.
- Added `GET /api/student/jobs/{job_id}/eligible-analyses`. It requires the student role and returns only that student's unlinked analyses associated with the requested active, approved-company job. Legacy rows without a `job_id` in report metadata are matched by job title, consistent with the existing apply endpoint.
- Existing `POST /api/student/jobs/{job_id}/apply` and `GET /api/student/applications` remain the submission and application-list endpoints. The application creation transaction and duplicate protection remain in the existing implementation.

## UI changes

- Browse Jobs now shows employer, location, description, required skills, search, location filtering, and job loading, error, and empty states. A responsive details dialog shows required and preferred skills (with an explicit “not specified” message where the data model has none).
- Job details let a student load and select an eligible analysis, submit it through the existing apply endpoint, and see success or API error feedback. Previously submitted jobs are identified from the student's application list.
- The Analyze Resume for This Job action remains available.
- My Applications now reads `/api/student/applications` and displays company, job, application date and status, plus linked match, verification, and final scores when present. The dashboard application KPI uses this list.
- Existing upload, analysis, skill-gap, roadmap, quiz, history, authentication, and navigation flows were retained.

## Backend pytest suite

- `cd backend; $env:DATABASE_URL='sqlite:///:memory:'; .\venv\Scripts\python.exe -m pytest -q` — **failed during collection** because pytest discovered the pre-existing backup file `backend/_backups_phase2_2/test_api_20261201_183200.backup.py`, which fails import with `ModuleNotFoundError: No module named 'test_api_20261201_183200'`.
- `cd backend; $env:DATABASE_URL='sqlite:///:memory:'; .\venv\Scripts\python.exe -m pytest -q tests/test_api.py` — started but produced no test result; interrupted after it remained stalled.
- `cd backend; $env:DATABASE_URL='sqlite:///:memory:'; .\venv\Scripts\python.exe -m pytest tests/test_api.py -vv -k 'phase2a_student_my_applications_endpoint_and_isolation or phase2a_explicit_apply_validation_and_duplicate_409' --tb=short` — collected 138 tests and selected 2, but stalled at the first selected test without a result; interrupted.

Therefore, no pytest pass is claimed. The added assertions extend the existing Phase 2A API coverage for eligible analyses, company listing details, role restrictions, and per-student scoping.

## Frontend regression tests

- The student dashboard Playwright spec was updated and extended with job details and application-submission coverage.
- `cd frontend; npm.cmd exec -- playwright test -- tests/student-dashboard.spec.js` — did not return test results; interrupted after the configured Vite server started and the runner remained stalled.
- `cd frontend; .\node_modules\.bin\playwright.cmd test tests/student-dashboard.spec.js --workers=1 --timeout=20000` — Vite started, but the runner produced no test result and was interrupted.

Frontend Playwright tests are **not verified as passing** in this run.

## Frontend production build

- `cd frontend; npm.cmd run build` — **passed** twice. The final build completed successfully. Vite reported the existing large-chunk advisory for the 513.33 kB main JavaScript bundle.

## Database integrity

The configured project SQLite file was inspected using SQLite read-only mode before and after the work. Backend test commands were configured to use an in-memory database. No migration or write operation was run against the project database.

| Table | Before | After |
|---|---:|---:|
| `analysis_history` | 43 | 43 |
| `applications` | 37 | 37 |
| `company_profiles` | 2 | 2 |
| `jobs` | 19 | 19 |
| `users` | 4 | 4 |

## Known limitations

- Preferred skills are not represented in the current `Job` model or job creation API. The UI labels them as unspecified; no schema change or migration was introduced.
- The pytest collection issue from backup files and the stalled API/Playwright runners prevented a passing automated regression result from being established. The successful production build confirms compilation and bundling only.
- No changes were made to existing database records; row counts remained unchanged.
