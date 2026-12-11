# Resume Skill Gap Analyzer

An academic full-stack web application that parses student resumes (PDF/DOCX), extracts technical and domain skills, compares candidate profiles against active company job postings using rule-based skill matching, TF-IDF cosine similarity, and a scikit-learn regression predictor, verifies technical proficiency through a short Q&A quiz, and supports an end-to-end employer screening and application tracking workflow.

---

## Main Features

### Student Portal
- **Account Authentication:** Email/password registration and login (`JWT`), plus optional Google Sign-In when `GOOGLE_CLIENT_ID` / `VITE_GOOGLE_CLIENT_ID` is configured.
- **Resume Upload & Analysis (`POST /api/analyze`):** Extracts text from PDF (`pypdf`) and DOCX (`python-docx`) files up to 5 MB, checks file magic headers, identifies matched/missing required and preferred skills, calculates skill match %, TF-IDF text similarity %, overall score (`70%` match + `30%` similarity), and ML-predicted score, and stores standalone `AnalysisHistory` records.
- **Browse Jobs & Explicit Job Application:** Filters active jobs from approved employers by keyword and location, displays role details, lets students choose an eligible unlinked analysis (`GET /api/student/jobs/{job_id}/eligible-analyses`), and submits explicit applications (`POST /api/student/jobs/{job_id}/apply`) with duplicate prevention (`HTTP 409`).
- **Application & History Tracking:** View submitted applications (`GET /api/student/applications`), inspect detailed historical reports (`GET /api/history/{history_id}`), and delete unlinked history reports.
- **Skill Verification Quiz:** Generates role-relevant conceptual questions (`VERIFICATION_RULES`), grades responses server-side, and computes a verified Final Score (`40%` skill match + `20%` similarity + `40%` verification score).
- **Personalized Learning Roadmaps:** Interactive 3-stage study paths, prerequisite evaluation, and curated documentation/video resources across 59 cataloged skills.

### Employer / Company Portal
- **Company Registration & Approval Workflow:** Companies register with organization profile details and wait for superadmin verification before dashboard access is unlocked.
- **Job Posting & Management:** Create, update, and soft-deactivate (`is_active`) company job postings with skill requirements and location metadata.
- **Candidate Screening & Shortlisted Export:** Review applicants per job, update application statuses (`pending`, `shortlisted`, `rejected`), download stored candidate resumes securely, and export shortlisted candidates to `.xlsx` workbooks (`openpyxl`) with spreadsheet formula-injection neutralization.

### Platform Superadmin Portal
- **Employer Verification Queue:** Provisioned via CLI (`backend/create_superadmin.py`); reviews pending companies, approves or rejects registrations with audit reasons, and cannot access candidate resumes directly.

---

## Technology Stack

- **Backend:** Python 3.11+, FastAPI (`0.141.1`), Uvicorn (`0.53.0`), SQLAlchemy (`2.1.6`), SQLite (default development DB), Pydantic (`2.13.5`)
- **Security & Auth:** `pwdlib` (Argon2-recommended password hashing), `PyJWT` (`HS256`), `google-auth` (optional), configurable sliding-window rate limiting
- **NLP, ML & Document Processing:** `pypdf`, `python-docx`, `scikit-learn` (`TF-IDF` + `LinearRegression`), `pandas`, `numpy`, `joblib`, `openpyxl`
- **Frontend:** React (`19.2.8`), Vite (`8.3.0`), Recharts (`3.11.0`), Lucide React (`1.77.0`)
- **Testing & Tooling:** `pytest` (`9.1.1`), Playwright (`1.64.1`), ESLint (`10.10.0`), Node.js built-in test assertions

---

## Architecture Overview

```text
Resume-Skill-Gap-Analyzer/
├── backend/
│   ├── main.py                  # FastAPI endpoints, parsing, matching, scoring, export
│   ├── auth.py                  # Registration, login, Google OAuth, RBAC dependencies
│   ├── models.py                # SQLAlchemy models (User, CompanyProfile, Job, Application, AnalysisHistory)
│   ├── database.py              # SQLAlchemy engine/session setup (SQLite default)
│   ├── security.py              # Password hashing & required JWT_SECRET_KEY validation
│   ├── rate_limiter.py          # In-memory / optional Redis sliding-window rate limiter
│   ├── backup_db.py             # Non-blocking SQLite VACUUM INTO snapshot utility
│   ├── create_admin.py          # Interactive CLI to seed an approved company account
│   ├── create_superadmin.py     # Interactive CLI to seed the single platform superadmin
│   ├── reset_admin_password.py  # Interactive CLI to reset a company account password
│   ├── ml/                      # Synthetic training generator, CSV dataset, model.pkl
│   └── tests/test_api.py        # FastAPI + SQLAlchemy backend test suite
├── frontend/
│   ├── src/                     # React SPA (Student, Company, Superadmin, Results & Roadmaps)
│   ├── tests/                   # Playwright E2E specs & Node roadmap regression tests
│   └── vite.config.js           # Dev server (port 5174) with /api proxy to port 8000
├── docker-compose.yml           # Local container stack definition (Nginx + single-worker FastAPI)
└── pytest.ini                   # Root pytest configuration excluding backup/archive folders
```

### Data Separation & Concurrency Model
- `POST /api/analyze` records only an `AnalysisHistory` row (`application_id = NULL`) and never creates or overwrites a job application.
- `POST /api/student/jobs/{job_id}/apply` validates student ownership of the `AnalysisHistory` row, active/approved status of the target job and employer, and uses SQLite `BEGIN IMMEDIATE` serialization with retry backoff to prevent duplicate applications per `(job_id, student_email)`.

---

## Environment Variable Setup

Do **not** commit `.env` files to source control. Create environment files from the provided templates:

### Backend (`backend/.env` from `backend/.env.example`)
1. Copy `backend/.env.example` to `backend/.env`.
2. Configure key variables:
   - `ENVIRONMENT` (`development` | `production` | `test`)
   - `JWT_SECRET_KEY`: **Required** cryptographic secret (e.g., generated via `openssl rand -hex 32`); startup raises `RuntimeError` if omitted.
   - `GOOGLE_CLIENT_ID`: Optional Google OAuth client ID (leave blank to disable Google Sign-In).
   - `DATABASE_URL`: Optional SQLAlchemy URL (defaults to local `sqlite:///backend/resume_analyzer.db`).
   - `ALLOWED_ORIGINS`: Comma-separated CORS origins (defaults include `http://localhost:5174` / `http://127.0.0.1:5174`).
   - `RATE_LIMIT_*` & optional `REDIS_URL`
   - `ENABLE_DOCS` (`true` | `false`)

### Frontend (`frontend/.env` from `frontend/.env.example`)
1. Copy `frontend/.env.example` to `frontend/.env`.
2. Configure key variables:
   - `VITE_GOOGLE_CLIENT_ID`: Optional Google OAuth client ID for login UI.
   - `VITE_API_BASE_URL`: Leave blank when using Vite's `/api` dev proxy (`vite.config.js`) or Nginx same-origin reverse proxy.

---

## Local Installation & Startup

### 1. Backend Setup
```bash
cd backend
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
```

Start the backend API with **a single worker** (required for SQLite lock serialization):
```bash
uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
```

Optional CLI administration utilities (run inside `backend/`):
- Seed platform superadmin: `python create_superadmin.py`
- Seed approved company account: `python create_admin.py`
- Reset company password: `python reset_admin_password.py`
- Create verified SQLite snapshot: `python backup_db.py`

### 2. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
The Vite development server runs on `http://localhost:5174` and proxies `/api/*` requests to `http://127.0.0.1:8000`.

### 3. Container Setup Note
`docker-compose.yml`, `backend/Dockerfile`, and `frontend/Dockerfile` define a two-container setup (Nginx on port `80` proxying `/api/` to a single-worker FastAPI service on port `8000` with persistent volumes for SQLite data, uploads, and backups). Ensure `backend/.env` exists before launching containers, and restrict direct exposure of port `8000` in public environments so traffic enters through Nginx.

---

## Testing & Verification Commands

### Backend Tests (Isolated In-Memory SQLite)
Run from the project root or `backend/`:
```powershell
# PowerShell (Windows)
cd backend
$env:DATABASE_URL="sqlite:///:memory:"
.\venv\Scripts\python.exe -m pytest -v
```
```bash
# macOS/Linux
cd backend
DATABASE_URL=sqlite:///:memory: pytest -v
```

### Frontend Unit/Regression Tests, Build & Playwright UI Suite
```bash
cd frontend

# Roadmap catalog & prerequisite utility tests
node tests/learningRoadmapRegression.test.mjs

# Production bundle build
npm run build

# Playwright UI tests (uses mocked /api/* route fixtures in headless Chromium)
npx playwright test tests/student-dashboard.spec.js --workers=1
```

---

## ML Model & Dataset Overview

- **`backend/ml/generate_dataset.py`:** Generates `backend/ml/dataset.csv` (`500` synthetic numeric rows, no user or resume text) with features `skill_match`, `text_similarity`, `resume_length`, and `jd_length`, and target `match_score`.
- **`backend/ml/train_model.py`:** Evaluates `LinearRegression` and `RandomForestRegressor` on an 80/20 split (`random_state=42`) and serializes the trained `LinearRegression` model to `backend/ml/model.pkl`.
- **`backend/ml/model.pkl`:** Required runtime asset loaded on FastAPI startup to produce `ml_predicted_score` alongside deterministic rule-based and TF-IDF scores.

---

## Security Notes

- Passwords are hashed using `pwdlib`'s recommended Argon2 configuration (`security.py`) and never stored or returned in plaintext.
- JWT authentication enforces role-based access control (`student`, `company`, `superadmin`) via `require_role(...)` dependencies.
- `ApplyJobRequest` uses Pydantic `ConfigDict(extra="forbid")` so clients cannot spoof `student_email`, resume filenames, or scores during application submission; analysis and application ownership are checked server-side.
- Resume uploads validate extensions (`.pdf`, `.docx`), 5 MB size limits, and binary signatures (`%PDF`, `PK\x03\x04`), and recruiter file downloads enforce company ownership and path containment inside `uploads/resumes/`.
- Shortlisted Excel exports sanitize cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` to prevent CSV/spreadsheet formula injection.

---

## Current Limitations

- **Preferred Skills Schema:** The `Job` database table stores `required_skills` and `description` without a separate `preferred_skills` column; `GET /api/student/jobs` returns `preferred_skills: null` unless parsed during `/api/analyze` from structured description sections.
- **SQLite Concurrency Model:** Default persistence uses SQLite with single-worker Uvicorn (`--workers 1`) and `BEGIN IMMEDIATE` application transactions; horizontal multi-worker scaling requires migrating to a server database (e.g., PostgreSQL) and configuring `REDIS_URL` for distributed rate limiting.
- **Text-Based PDF Requirement:** Scanned image-only PDFs without extractable text are rejected honestly (`400`) because OCR is not included.
- **Playwright Suite Scope:** Frontend `.spec.js` Playwright suites validate UI flows against mocked HTTP fixtures rather than a live database-backed server.
