from pathlib import Path
from datetime import datetime, timezone
from typing import Literal
import unicodedata
import time
import io
import re
import json
import os
import uuid
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator
from fastapi.responses import FileResponse, StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from database import Base, engine, get_db, SessionLocal
import models
from auth import router as auth_router, require_role, get_current_user

MAX_RESUME_SIZE = 5 * 1024 * 1024  # 5 MB
import joblib
import pandas as pd
from docx import Document
from docx.text.paragraph import Paragraph
from docx.table import Table
from fastapi import (
    BackgroundTasks,
    FastAPI,
    UploadFile,
    File,
    Form,
    HTTPException,
    Request,
    Depends,
    status,
)
import random
from sqlalchemy import text, update, select, func
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, defer
from fastapi.middleware.cors import CORSMiddleware
from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from rate_limiter import enforce_rate_limit, RATE_LIMIT_ANALYZE

# ==================================================
# PATHS AND ML MODEL
# ==================================================

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
MODEL_PATH = BASE_DIR / "ml" / "model.pkl"
UPLOAD_DIR = BASE_DIR / "uploads" / "resumes"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

if not MODEL_PATH.is_file():
    raise RuntimeError(f"ML model file not found: {MODEL_PATH}")

try:
    ml_model = joblib.load(MODEL_PATH)
except Exception as exc:
    raise RuntimeError(f"Could not load the ML model: {MODEL_PATH}") from exc


# ==================================================
# FASTAPI APP
# ==================================================

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "true" if ENVIRONMENT != "production" else "false").strip().lower() == "true"

app = FastAPI(
    title="Resume Skill Gap Analyzer",
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)
# Database tables initialization
Base.metadata.create_all(bind=engine)


def ensure_company_profile_columns():
    """Idempotently adds missing company profile columns."""
    from sqlalchemy import inspect

    inspector = inspect(engine)
    if not inspector.has_table("company_profiles"):
        return

    cols = {
        column["name"]
        for column in inspector.get_columns("company_profiles")
    }

    with engine.begin() as conn:
        if "contact_person" not in cols:
            conn.execute(text("ALTER TABLE company_profiles ADD COLUMN contact_person VARCHAR(200)"))
        if "phone_number" not in cols:
            conn.execute(text("ALTER TABLE company_profiles ADD COLUMN phone_number VARCHAR(50)"))
        if "verification_status" not in cols:
            conn.execute(text("ALTER TABLE company_profiles ADD COLUMN verification_status VARCHAR(20) NOT NULL DEFAULT 'approved'"))
        if "reviewed_by" not in cols:
            conn.execute(text("ALTER TABLE company_profiles ADD COLUMN reviewed_by INTEGER REFERENCES users(id)"))
        if "reviewed_at" not in cols:
            conn.execute(text("ALTER TABLE company_profiles ADD COLUMN reviewed_at DATETIME"))
        if "rejection_reason" not in cols:
            conn.execute(text("ALTER TABLE company_profiles ADD COLUMN rejection_reason TEXT"))


ensure_company_profile_columns()

# Authentication routes
app.include_router(auth_router)

# ==================================================
# ADMIN JOB REQUEST MODELS
# ==================================================

MAX_JOB_DESCRIPTION_LENGTH = 15000
MAX_JOB_SKILLS_LENGTH = 2000


class JobCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=MAX_JOB_DESCRIPTION_LENGTH)
    required_skills: str = Field(min_length=1, max_length=MAX_JOB_SKILLS_LENGTH)
    location: str | None = Field(default=None, max_length=200)

    @field_validator("title", "description", "required_skills")
    @classmethod
    def validate_non_empty_text(cls, value: str, info) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} cannot be empty or whitespace only.")
        return cleaned

    @field_validator("location")
    @classmethod
    def normalize_location(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class JobUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=MAX_JOB_DESCRIPTION_LENGTH)
    required_skills: str | None = Field(default=None, min_length=1, max_length=MAX_JOB_SKILLS_LENGTH)
    location: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None

    @field_validator("title", "description", "required_skills")
    @classmethod
    def validate_optional_non_empty_text(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} cannot be empty or whitespace only.")
        return cleaned

    @field_validator("location")
    @classmethod
    def normalize_optional_location(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


# ==================================================
# ADMIN JOB MANAGEMENT APIs
# ==================================================

def get_admin_company(db: Session, user: models.User):
    company = db.query(models.CompanyProfile).filter(
        models.CompanyProfile.user_id == user.id
    ).first()

    if not company:
        raise HTTPException(
            status_code=404,
            detail="Company profile not found."
        )

    v_status = (company.verification_status or "").strip().lower()
    if v_status != "approved":
        if v_status == "rejected":
            reason_text = (company.rejection_reason or "").strip()
            reason_suffix = f" Reason: {reason_text}" if reason_text else ""
            detail = (
                "Your company registration was rejected and cannot access recruiter resources."
                f"{reason_suffix}"
            )
        else:
            detail = (
                "Your company account is pending administrative verification. "
                "Recruiter dashboard and candidate screening data cannot be accessed until approved."
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )

    return company


# ==================================================
# PLATFORM SUPERADMIN COMPANY APPROVAL APIs
# ==================================================


class CompanyVerificationUpdateRequest(BaseModel):
    status: Literal["approved", "rejected"]
    rejection_reason: str | None = Field(default=None, max_length=1000)


@app.get("/api/superadmin/companies")
def list_companies_for_superadmin(
    status: Literal["pending", "approved", "rejected", "all"] = "pending",
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("superadmin")),
):
    rows = (
        db.query(models.CompanyProfile, models.User)
        .join(models.User, models.CompanyProfile.user_id == models.User.id)
        .filter(models.User.role == "company")
        .order_by(models.CompanyProfile.id.desc())
        .all()
    )

    counts = {
        "total": len(rows),
        "pending": sum(1 for c, _ in rows if (c.verification_status or "").lower() == "pending"),
        "approved": sum(1 for c, _ in rows if (c.verification_status or "").lower() == "approved"),
        "rejected": sum(1 for c, _ in rows if (c.verification_status or "").lower() == "rejected"),
    }

    if status == "all":
        filtered_rows = rows
    else:
        filtered_rows = [
            (c, u)
            for c, u in rows
            if (c.verification_status or "").strip().lower() == status
        ]

    reviewer_ids = {c.reviewed_by for c, _ in filtered_rows if c.reviewed_by is not None}
    reviewer_emails: dict[int, str] = {}
    if reviewer_ids:
        reviewer_users = db.query(models.User).filter(models.User.id.in_(reviewer_ids)).all()
        reviewer_emails = {ru.id: ru.email for ru in reviewer_users}

    companies = [
        {
            "company_id": c.id,
            "company_name": c.company_name,
            "official_email": u.email,
            "contact_person": c.contact_person,
            "phone_number": c.phone_number,
            "website": c.website,
            "description": c.description,
            "verification_status": c.verification_status,
            "registered_at": (
                u.created_at.isoformat() if hasattr(u.created_at, "isoformat") else str(u.created_at)
            ),
            "reviewed_at": (
                c.reviewed_at.isoformat()
                if c.reviewed_at and hasattr(c.reviewed_at, "isoformat")
                else (str(c.reviewed_at) if c.reviewed_at else None)
            ),
            "reviewed_by": c.reviewed_by,
            "reviewed_by_email": reviewer_emails.get(c.reviewed_by) if c.reviewed_by else None,
            "rejection_reason": c.rejection_reason,
        }
        for c, u in filtered_rows
    ]

    return {
        "counts": counts,
        "companies": companies,
    }


@app.put("/api/superadmin/companies/{company_id}/verification")
def update_company_verification(
    company_id: int,
    data: CompanyVerificationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("superadmin")),
):
    pair = (
        db.query(models.CompanyProfile, models.User)
        .join(models.User, models.CompanyProfile.user_id == models.User.id)
        .filter(
            models.CompanyProfile.id == company_id,
            models.User.role == "company",
        )
        .first()
    )
    if not pair:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company profile not found.",
        )

    company, target_user = pair
    current_status = (company.verification_status or "").strip().lower()
    if current_status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Invalid state transition: company verification status is already "
                f"'{company.verification_status}' and cannot transition to '{data.status}'."
            ),
        )

    clean_reason = (data.rejection_reason or "").strip()
    if data.status == "rejected" and not clean_reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Rejection reason is required when rejecting a company registration.",
        )

    try:
        company.verification_status = data.status
        company.reviewed_by = current_user.id
        company.reviewed_at = models.utc_now()
        company.rejection_reason = clean_reason if data.status == "rejected" else None
        db.commit()
        db.refresh(company)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not update company verification status.",
        )

    return {
        "message": f"Company registration {data.status} successfully.",
        "company_id": company.id,
        "company_name": company.company_name,
        "official_email": target_user.email,
        "verification_status": company.verification_status,
        "reviewed_by": company.reviewed_by,
        "reviewed_by_email": current_user.email,
        "reviewed_at": (
            company.reviewed_at.isoformat()
            if company.reviewed_at and hasattr(company.reviewed_at, "isoformat")
            else str(company.reviewed_at)
        ),
        "rejection_reason": company.rejection_reason,
    }


# GET ALL COMPANY JOBS
@app.get("/api/admin/jobs")
def get_admin_jobs(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    company = get_admin_company(db, current_user)

    applicant_count_subq = (
        select(func.count(models.Application.id))
        .where(models.Application.job_id == models.Job.id)
        .correlate(models.Job)
        .scalar_subquery()
    )

    results = (
        db.query(models.Job, applicant_count_subq.label("applicant_count"))
        .filter(models.Job.company_id == company.id)
        .order_by(models.Job.id.desc())
        .all()
    )

    return [
        {
            "id": job.id,
            "title": job.title,
            "description": job.description,
            "required_skills": job.required_skills,
            "location": job.location,
            "is_active": job.is_active,
            "created_at": job.created_at,
            "applicants": applicant_count or 0,
        }
        for job, applicant_count in results
    ]

# GET ACTIVE JOBS FOR STUDENTS
@app.get("/api/student/jobs")
def get_student_jobs(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    jobs = (
        db.query(models.Job, models.CompanyProfile)
        .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
        .filter(
            models.Job.is_active == True,
            models.CompanyProfile.verification_status == "approved",
        )
        .order_by(models.Job.id.desc())
        .all()
    )

    return [
        {
            "id": job.id,
            "title": job.title,
            "company_name": company.company_name,
            "description": job.description,
            "required_skills": job.required_skills,
            "preferred_skills": None,
            "location": job.location,
            "created_at": job.created_at,
        }
        for job, company in jobs
    ]


@app.get("/api/student/jobs/{job_id}/eligible-analyses")
def get_eligible_job_analyses(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    job = (
        db.query(models.Job)
        .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
        .filter(
            models.Job.id == job_id,
            models.Job.is_active == True,
            models.CompanyProfile.verification_status == "approved",
        )
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Selected job not found or inactive.")

    records = (
        db.query(models.AnalysisHistory)
        .filter(
            models.AnalysisHistory.user_id == current_user.id,
            models.AnalysisHistory.application_id.is_(None),
        )
        .order_by(models.AnalysisHistory.created_at.desc(), models.AnalysisHistory.id.desc())
        .all()
    )
    eligible = []
    for record in records:
        try:
            report_data = json.loads(record.report_data or "{}")
        except (TypeError, ValueError):
            report_data = {}
        history_job_id = report_data.get("job_id")
        if history_job_id is not None:
            try:
                matches_job = (
                    not isinstance(history_job_id, bool)
                    and int(history_job_id) == job.id
                )
            except (TypeError, ValueError):
                matches_job = False
        else:
            matches_job = (
                (record.job_title or "").strip().casefold()
                == (job.title or "").strip().casefold()
            )
        if matches_job and (record.resume_filename or "").strip():
            eligible.append({
                "id": record.id,
                "resume_filename": record.resume_filename,
                "job_title": record.job_title,
                "match_score": record.match_score,
                "verification_score": record.verification_score,
                "final_score": record.final_score,
                "created_at": record.created_at,
            })
    return eligible


class ApplyJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    analysis_history_id: int = Field(gt=0)


@app.post("/api/student/jobs/{job_id}/apply", status_code=201)
def apply_to_job(
    job_id: int,
    data: ApplyJobRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    student_email_norm = (current_user.email or "").strip().lower()
    if not student_email_norm:
        raise HTTPException(
            status_code=400,
            detail="Authenticated student email is required to apply.",
        )

    job = (
        db.query(models.Job)
        .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
        .filter(
            models.Job.id == job_id,
            models.Job.is_active == True,
            models.CompanyProfile.verification_status == "approved",
        )
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=404,
            detail="Selected job not found or inactive.",
        )

    history = (
        db.query(models.AnalysisHistory)
        .filter(
            models.AnalysisHistory.id == data.analysis_history_id,
            models.AnalysisHistory.user_id == current_user.id,
        )
        .first()
    )
    if not history:
        raise HTTPException(
            status_code=404,
            detail="Analysis history record not found.",
        )

    try:
        report_data = json.loads(history.report_data or "{}")
    except Exception:
        report_data = {}

    history_job_id = report_data.get("job_id")
    if history_job_id is not None:
        try:
            parsed_job_id = int(history_job_id)
        except (TypeError, ValueError):
            parsed_job_id = None
        if parsed_job_id != job.id:
            raise HTTPException(
                status_code=400,
                detail="Selected analysis history was created for a different job.",
            )
    else:
        if (history.job_title or "").strip().lower() != (job.title or "").strip().lower():
            raise HTTPException(
                status_code=400,
                detail="Selected analysis history does not match the target job.",
            )

    if not (history.resume_filename or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Selected analysis history does not contain a valid resume.",
        )

    # Close read transaction before acquiring explicit write lock
    db.rollback()

    max_db_retries = 5
    base_retry_delay = 0.05
    application: models.Application | None = None
    linked_history: models.AnalysisHistory | None = None
    company_name: str | None = None
    job_title_val: str = job.title

    for attempt in range(max_db_retries):
        try:
            if engine.dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))

            locked_pair = (
                db.query(models.Job, models.CompanyProfile)
                .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
                .filter(
                    models.Job.id == job_id,
                    models.Job.is_active == True,
                    models.CompanyProfile.verification_status == "approved",
                )
                .with_for_update()
                .first()
            )
            if not locked_pair:
                db.rollback()
                raise HTTPException(
                    status_code=404,
                    detail="Selected job not found or inactive.",
                )

            active_job, company_prof = locked_pair
            company_name = company_prof.company_name
            job_title_val = active_job.title

            existing_application = (
                db.query(models.Application)
                .filter(
                    models.Application.job_id == active_job.id,
                    func.lower(func.trim(models.Application.student_email)) == student_email_norm,
                )
                .first()
            )
            if existing_application:
                db.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="You have already applied for this job.",
                )

            history_locked = (
                db.query(models.AnalysisHistory)
                .filter(
                    models.AnalysisHistory.id == data.analysis_history_id,
                    models.AnalysisHistory.user_id == current_user.id,
                )
                .first()
            )
            if not history_locked:
                db.rollback()
                raise HTTPException(
                    status_code=404,
                    detail="Analysis history record not found.",
                )
            if history_locked.application_id is not None:
                db.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="This analysis record is already linked to a submitted job application.",
                )

            application = models.Application(
                job_id=active_job.id,
                student_email=student_email_norm,
                resume_filename=history_locked.resume_filename,
                skill_match=history_locked.match_score,
                status="pending",
                created_at=models.utc_now(),
            )
            db.add(application)
            db.flush()

            history_locked.application_id = application.id
            db.commit()
            db.refresh(application)
            db.refresh(history_locked)
            linked_history = history_locked
            break
        except HTTPException:
            raise
        except OperationalError as op_exc:
            db.rollback()
            is_busy = any(
                term in str(op_exc).lower()
                for term in ("database is locked", "busy", "cannot start a transaction")
            )
            if is_busy and attempt < max_db_retries - 1:
                sleep_interval = base_retry_delay * (2 ** attempt) + random.uniform(0.01, 0.03)
                time.sleep(sleep_interval)
                continue
            raise HTTPException(
                status_code=503,
                detail="Database is busy under concurrent load. Please retry.",
            ) from op_exc
        except Exception as exc:
            db.rollback()
            raise HTTPException(
                status_code=500,
                detail="Could not submit the job application.",
            ) from exc

    applied_iso = (
        application.created_at.isoformat()
        if hasattr(application.created_at, "isoformat")
        else str(application.created_at)
    )

    return {
        "message": "Job application submitted successfully.",
        "application_id": application.id,
        "job_id": application.job_id,
        "job_title": job_title_val,
        "company_name": company_name,
        "analysis_history_id": linked_history.id,
        "application_status": application.status,
        "status": application.status,
        "skill_match": application.skill_match,
        "match_score": linked_history.match_score,
        "verification_score": linked_history.verification_score,
        "final_score": linked_history.final_score,
        "applied_date": applied_iso,
    }


@app.get("/api/student/applications")
def get_student_applications(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    student_email_norm = (current_user.email or "").strip().lower()
    rows = (
        db.query(models.Application, models.Job, models.CompanyProfile)
        .join(models.Job, models.Application.job_id == models.Job.id)
        .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
        .filter(func.lower(func.trim(models.Application.student_email)) == student_email_norm)
        .order_by(models.Application.created_at.desc(), models.Application.id.desc())
        .all()
    )

    if not rows:
        return []

    app_ids = [app_item.id for app_item, _, _ in rows]
    histories = (
        db.query(models.AnalysisHistory)
        .filter(
            models.AnalysisHistory.application_id.in_(app_ids),
            models.AnalysisHistory.user_id == current_user.id,
        )
        .all()
    )
    histories_by_app: dict[int, list[models.AnalysisHistory]] = {}
    for h in histories:
        if h.application_id is not None:
            histories_by_app.setdefault(h.application_id, []).append(h)

    output = []
    for app_item, job_item, company_item in rows:
        app_histories = histories_by_app.get(app_item.id, [])
        chosen_history = None
        finalized = [h for h in app_histories if h.final_score is not None]
        if finalized:
            chosen_history = sorted(
                finalized,
                key=lambda h: (h.created_at, h.id),
                reverse=True,
            )[0]
        elif app_histories:
            chosen_history = sorted(
                app_histories,
                key=lambda h: (h.created_at, h.id),
                reverse=True,
            )[0]

        applied_iso = (
            app_item.created_at.isoformat()
            if hasattr(app_item.created_at, "isoformat")
            else str(app_item.created_at)
        )
        output.append(
            {
                "application_id": app_item.id,
                "job_id": job_item.id,
                "job_title": job_item.title,
                "company_name": company_item.company_name,
                "application_status": app_item.status,
                "applied_date": applied_iso,
                "linked_analysis_id": chosen_history.id if chosen_history else None,
                "resume_filename": app_item.resume_filename,
                "match_score": chosen_history.match_score if chosen_history else app_item.skill_match,
                "verification_score": chosen_history.verification_score if chosen_history else None,
                "final_score": chosen_history.final_score if chosen_history else None,
            }
        )

    return output

# CREATE JOB
@app.post("/api/admin/jobs", status_code=201)
def create_admin_job(
    data: JobCreateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    company = get_admin_company(db, current_user)

    if not data.title.strip() or not data.description.strip():
        raise HTTPException(
            status_code=400,
            detail="Job title and description are required."
        )

    if not data.required_skills.strip():
        raise HTTPException(
            status_code=400,
            detail="Required skills cannot be empty."
        )

    clean_location = data.location.strip() if isinstance(data.location, str) and data.location.strip() else None

    job = models.Job(
        company_id=company.id,
        title=data.title.strip(),
        description=data.description.strip(),
        required_skills=data.required_skills.strip(),
        location=clean_location,
    )

    db.add(job)
    db.commit()
    db.refresh(job)

    return {
        "message": "Job created successfully.",
        "id": job.id,
        "title": job.title,
        "description": job.description,
        "required_skills": job.required_skills,
        "location": job.location,
        "is_active": job.is_active,
    }


# UPDATE JOB
@app.put("/api/admin/jobs/{job_id}")
def update_admin_job(
    job_id: int,
    data: JobUpdateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    company = get_admin_company(db, current_user)

    job = db.query(models.Job).filter(
        models.Job.id == job_id,
        models.Job.company_id == company.id
    ).first()

    if not job:
        raise HTTPException(
            status_code=404,
            detail="Job not found."
        )

    updates = data.model_dump(exclude_unset=True)

    for field, value in updates.items():
        if field == "location":
            value = value.strip() if isinstance(value, str) else value
            value = value or None
        elif field in ("title", "description", "required_skills"):
            if not isinstance(value, str) or not value.strip():
                raise HTTPException(
                    status_code=400,
                    detail=f"{field} cannot be empty."
                )
            value = value.strip()
        elif value is None:
            raise HTTPException(
                status_code=400,
                detail=f"{field} cannot be empty."
            )

        setattr(job, field, value)

    db.commit()
    db.refresh(job)

    return {
        "message": "Job updated successfully.",
        "id": job.id,
        "title": job.title,
        "description": job.description,
        "required_skills": job.required_skills,
        "location": job.location,
        "is_active": job.is_active,
    }


# DEACTIVATE JOB
@app.delete("/api/admin/jobs/{job_id}")
def deactivate_admin_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    company = get_admin_company(db, current_user)

    job = db.query(models.Job).filter(
        models.Job.id == job_id,
        models.Job.company_id == company.id
    ).first()

    if not job:
        raise HTTPException(
            status_code=404,
            detail="Job not found."
        )

    job.is_active = False
    db.commit()

    return {
        "message": "Job deactivated successfully."
    }


# ==================================================
# COMPANY APPLICANT & APPLICATION APIs
# ==================================================

ALLOWED_APPLICATION_STATUSES = {
    "pending": "Pending",
    "shortlisted": "Shortlisted",
    "rejected": "Rejected",
}


class ApplicationStatusUpdateRequest(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def validate_allowed_status(cls, value: str) -> str:
        normalized = (value or "").strip().lower()
        if normalized not in ALLOWED_APPLICATION_STATUSES:
            raise ValueError(
                "Invalid application status. Allowed values: Pending, Shortlisted, Rejected."
            )
        return ALLOWED_APPLICATION_STATUSES[normalized]


def serialize_company_application(
    app_record: models.Application,
    job_record: models.Job,
    histories: list[models.AnalysisHistory],
) -> dict:
    """
    Deterministically serializes an application for company review.
    1. Prefers finalized history (final_score is not None), selecting the latest.
    2. Otherwise selects the latest available history.
    3. Gracefully handles applications with zero histories.
    """
    chosen_history = None
    finalized = [h for h in histories if h.final_score is not None]
    if finalized:
        chosen_history = sorted(
            finalized,
            key=lambda h: (h.created_at, h.id),
            reverse=True,
        )[0]
    elif histories:
        chosen_history = sorted(
            histories,
            key=lambda h: (h.created_at, h.id),
            reverse=True,
        )[0]

    verification_score = None
    final_score = None
    similarity_score = None
    ml_predicted_score = None
    matched_skills = []
    missing_skills = []
    verification_status = "not_available"

    if chosen_history:
        verification_score = chosen_history.verification_score
        final_score = chosen_history.final_score
        similarity_score = chosen_history.similarity_score
        ml_predicted_score = chosen_history.ml_predicted_score
        try:
            rdata = json.loads(chosen_history.report_data or "{}")
            matched_skills = rdata.get("matched_skills", [])
            missing_skills = rdata.get("missing_skills", [])
            expected_questions = rdata.get("expected_questions", [])
            if final_score is not None:
                verification_status = "completed"
            elif expected_questions:
                verification_status = "pending"
            else:
                verification_status = "not_available"
        except Exception:
            pass

    created_at_val = (
        app_record.created_at.isoformat()
        if hasattr(app_record.created_at, "isoformat")
        else str(app_record.created_at)
    )

    return {
        "application_id": app_record.id,
        "job_id": job_record.id,
        "job_title": job_record.title,
        "student_email": app_record.student_email,
        "resume_filename": app_record.resume_filename,
        "skill_match": app_record.skill_match,
        "similarity_score": similarity_score,
        "ml_predicted_score": ml_predicted_score,
        "verification_score": verification_score,
        "final_score": final_score,
        "verification_status": verification_status,
        "application_status": app_record.status,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "created_at": created_at_val,
    }


SHORTLISTED_EXPORT_HEADERS = [
    "Candidate ID",
    "Candidate Name",
    "Email",
    "Job Title",
    "Company Name",
    "Match Score",
    "Semantic Similarity Score",
    "ATS Score",
    "Quiz / Verification Score",
    "Verification Status",
    "Screening Status",
    "Applied Date",
    "Matched Skills",
    "Missing Skills",
]

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_excel_cell(value):
    """Neutralizes leading formula characters so spreadsheet clients treat cell text as data."""
    if not isinstance(value, str):
        return value
    if value.startswith(FORMULA_PREFIXES) or value.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def format_candidate_name(email: str | None) -> str:
    email_user = (email or "").split("@")[0].strip() or "Candidate"
    return email_user[0].upper() + email_user[1:].replace(".", " ")


def _excel_percent_or_na(score_value) -> float | str:
    if score_value is None:
        return "N/A"
    try:
        return round(float(score_value), 2) / 100.0
    except (TypeError, ValueError):
        return "N/A"


def _to_excel_naive_utc(dt: datetime | None):
    if dt is None:
        return "N/A"
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def build_shortlisted_workbook(rows: list[list]) -> io.BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = "Shortlisted Candidates"

    ws.append(SHORTLISTED_EXPORT_HEADERS)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="1E3A5F")
    header_alignment = Alignment(horizontal="left", vertical="center")

    for col_idx in range(1, len(SHORTLISTED_EXPORT_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
    ws.row_dimensions[1].height = 24

    percent_cols = {6, 7, 8, 9}
    date_col = 12
    for row_idx, row_values in enumerate(rows, start=2):
        ws.append([sanitize_excel_cell(v) for v in row_values])
        for col_idx in percent_cols:
            cell = ws.cell(row=row_idx, column=col_idx)
            if isinstance(cell.value, (int, float)):
                cell.number_format = "0.0%"
            cell.alignment = Alignment(horizontal="right", vertical="center")
        date_cell = ws.cell(row=row_idx, column=date_col)
        if isinstance(date_cell.value, datetime):
            date_cell.number_format = "yyyy-mm-dd"
        date_cell.alignment = Alignment(horizontal="center", vertical="center")

    last_col_letter = get_column_letter(len(SHORTLISTED_EXPORT_HEADERS))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{last_col_letter}{max(1, len(rows) + 1)}"

    for col_idx, header in enumerate(SHORTLISTED_EXPORT_HEADERS, start=1):
        max_len = len(header)
        for row_idx in range(2, len(rows) + 2):
            val = ws.cell(row=row_idx, column=col_idx).value
            if isinstance(val, datetime):
                display_len = 10
            elif col_idx in percent_cols and isinstance(val, (int, float)):
                display_len = 7
            else:
                display_len = len(str(val or ""))
            if display_len > max_len:
                max_len = display_len
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 14), 44)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


@app.get("/api/admin/applications/export/shortlisted")
def export_shortlisted_candidates_excel(
    job_id: int | None = None,
    q: str | None = None,
    company_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company", "superadmin")),
):
    target_company_id: int | None = None

    if current_user.role == "company":
        company = get_admin_company(db, current_user)
        if company_id is not None and company_id != company.id:
            raise HTTPException(
                status_code=403,
                detail="Not authorized to export candidates for another company.",
            )
        target_company_id = company.id
        if job_id is not None:
            job = (
                db.query(models.Job)
                .filter(
                    models.Job.id == job_id,
                    models.Job.company_id == company.id,
                )
                .first()
            )
            if not job:
                raise HTTPException(
                    status_code=404,
                    detail="Job not found or does not belong to your company.",
                )
    else:
        if company_id is not None:
            company_exists = (
                db.query(models.CompanyProfile)
                .filter(models.CompanyProfile.id == company_id)
                .first()
            )
            if not company_exists:
                raise HTTPException(status_code=404, detail="Company profile not found.")
            target_company_id = company_id
        if job_id is not None:
            job_exists = db.query(models.Job).filter(models.Job.id == job_id).first()
            if not job_exists:
                raise HTTPException(status_code=404, detail="Job not found.")
            if target_company_id is not None and job_exists.company_id != target_company_id:
                raise HTTPException(
                    status_code=404,
                    detail="Job not found for the selected company.",
                )

    query = (
        db.query(models.Application, models.Job, models.CompanyProfile)
        .join(models.Job, models.Application.job_id == models.Job.id)
        .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
        .filter(func.lower(func.trim(models.Application.status)) == "shortlisted")
    )

    if target_company_id is not None:
        query = query.filter(models.Job.company_id == target_company_id)
    if job_id is not None:
        query = query.filter(models.Application.job_id == job_id)

    results = query.order_by(models.Application.id.desc()).all()

    histories_by_app: dict[int, list[models.AnalysisHistory]] = {}
    users_by_email: dict[str, int] = {}
    if results:
        app_ids = [app_item.id for app_item, _, _ in results]
        histories = (
            db.query(models.AnalysisHistory)
            .filter(models.AnalysisHistory.application_id.in_(app_ids))
            .all()
        )
        for h in histories:
            if h.application_id:
                histories_by_app.setdefault(h.application_id, []).append(h)

        normalized_emails = {
            (app_item.student_email or "").strip().lower()
            for app_item, _, _ in results
            if app_item.student_email
        }
        if normalized_emails:
            matched_users = (
                db.query(models.User.id, models.User.email)
                .filter(func.lower(models.User.email).in_(normalized_emails))
                .all()
            )
            users_by_email = {
                (u_email or "").strip().lower(): u_id for u_id, u_email in matched_users
            }

    search_term = (q or "").strip().lower()
    export_rows: list[list] = []

    for app_item, job_item, company_item in results:
        app_histories = histories_by_app.get(app_item.id, [])
        serialized = serialize_company_application(app_item, job_item, app_histories)

        candidate_name = format_candidate_name(serialized["student_email"])
        matched_list = [str(s) for s in (serialized.get("matched_skills") or []) if str(s).strip()]
        missing_list = [str(s) for s in (serialized.get("missing_skills") or []) if str(s).strip()]

        if search_term:
            haystack = " ".join(
                [
                    candidate_name,
                    serialized.get("student_email") or "",
                    serialized.get("job_title") or "",
                    company_item.company_name or "",
                    " ".join(matched_list),
                    " ".join(missing_list),
                ]
            ).lower()
            if search_term not in haystack:
                continue

        email_key = (app_item.student_email or "").strip().lower()
        candidate_id = (
            users_by_email.get(email_key)
            or next((h.user_id for h in app_histories if h.user_id), None)
            or app_item.id
        )

        raw_hard = serialized.get("skill_match")
        raw_sem = serialized.get("similarity_score")
        ats_score = (
            round((float(raw_hard or 0) * 0.7) + (float(raw_sem or 0) * 0.3))
            if (raw_hard is not None or raw_sem is not None)
            else None
        )

        verif_raw = (serialized.get("verification_status") or "").strip().lower()
        verif_label = {
            "completed": "Completed",
            "pending": "Pending",
        }.get(verif_raw, "Not Available")

        export_rows.append(
            [
                candidate_id,
                candidate_name,
                serialized["student_email"],
                serialized["job_title"],
                company_item.company_name,
                _excel_percent_or_na(raw_hard),
                _excel_percent_or_na(raw_sem),
                _excel_percent_or_na(ats_score),
                _excel_percent_or_na(serialized.get("verification_score")),
                verif_label,
                app_item.status.strip(),
                _to_excel_naive_utc(app_item.created_at),
                ", ".join(matched_list) if matched_list else "None",
                ", ".join(missing_list) if missing_list else "None",
            ]
        )

    workbook_stream = build_shortlisted_workbook(export_rows)
    date_stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"Shortlisted_Candidates_{date_stamp}.xlsx"

    return StreamingResponse(
        workbook_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Shortlisted-Count": str(len(export_rows)),
        },
    )


@app.get("/api/admin/applications")
def get_admin_applications(
    job_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    company = get_admin_company(db, current_user)

    if job_id is not None:
        job = (
            db.query(models.Job)
            .filter(
                models.Job.id == job_id,
                models.Job.company_id == company.id,
            )
            .first()
        )
        if not job:
            raise HTTPException(
                status_code=404,
                detail="Job not found or does not belong to your company.",
            )

    query = (
        db.query(models.Application, models.Job)
        .join(models.Job, models.Application.job_id == models.Job.id)
        .filter(models.Job.company_id == company.id)
    )

    if job_id is not None:
        query = query.filter(models.Application.job_id == job_id)

    query = query.order_by(models.Application.id.desc())

    safe_limit = max(1, min(limit, 500))
    safe_offset = max(0, offset)
    results = query.offset(safe_offset).limit(safe_limit).all()

    if not results:
        return []

    app_ids = [app_item.id for app_item, _ in results]
    histories = (
        db.query(models.AnalysisHistory)
        .filter(models.AnalysisHistory.application_id.in_(app_ids))
        .all()
    )
    histories_by_app: dict[int, list[models.AnalysisHistory]] = {}
    for h in histories:
        if h.application_id:
            histories_by_app.setdefault(h.application_id, []).append(h)

    output = []
    for app_item, job_item in results:
        app_histories = histories_by_app.get(app_item.id, [])
        output.append(serialize_company_application(app_item, job_item, app_histories))

    return output


@app.get("/api/admin/jobs/{job_id}/applications")
def get_admin_job_applications(
    job_id: int,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    return get_admin_applications(
        job_id=job_id,
        limit=limit,
        offset=offset,
        db=db,
        current_user=current_user,
    )


@app.put("/api/admin/applications/{application_id}/status")
def update_application_status(
    application_id: int,
    data: ApplicationStatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("company")),
):
    company = get_admin_company(db, current_user)

    app_item = (
        db.query(models.Application)
        .join(models.Job, models.Application.job_id == models.Job.id)
        .filter(
            models.Application.id == application_id,
            models.Job.company_id == company.id,
        )
        .first()
    )
    if not app_item:
        raise HTTPException(
            status_code=404,
            detail="Application not found or does not belong to your company.",
        )

    clean_status = data.status
    app_item.status = clean_status
    db.commit()
    db.refresh(app_item)

    return {
        "message": "Application status updated successfully.",
        "application_id": app_item.id,
        "status": app_item.status,
    }


@app.get("/api/admin/applications/{application_id}/resume")
def get_application_resume(
    application_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """
    Securely serves the resume file associated with an application.
    Authorized for:
    1. The company owning the job.
    2. The student who submitted the application.
    """
    app_item = db.query(models.Application).filter(
        models.Application.id == application_id
    ).first()
    if not app_item:
        raise HTTPException(
            status_code=404,
            detail="Application not found."
        )

    # Authorization check
    if current_user.role in ("company", "admin"):
        company = get_admin_company(db, current_user)
        job = db.query(models.Job).filter(
            models.Job.id == app_item.job_id,
            models.Job.company_id == company.id,
        ).first()
        if not job:
            raise HTTPException(
                status_code=404,
                detail="Application not found or does not belong to your company."
            )
    elif current_user.role == "student":
        if (app_item.student_email or "").strip().lower() != (current_user.email or "").strip().lower():
            raise HTTPException(
                status_code=403,
                detail="You do not have permission to access this resume."
            )
    else:
        raise HTTPException(
            status_code=403,
            detail="Unauthorized role."
        )

    # 1. Check if app_item.resume_filename directly resolves to a stored file on disk
    stored_filename = None
    if app_item.resume_filename:
        direct_name = Path(app_item.resume_filename).name
        direct_path = (UPLOAD_DIR / direct_name).resolve()
        if direct_path.is_relative_to(UPLOAD_DIR.resolve()) and direct_path.is_file():
            stored_filename = direct_name

    # 2. If not found on disk directly, look up stored_resume_path in associated histories (latest first)
    histories = []
    if not stored_filename:
        histories = db.query(models.AnalysisHistory).filter(
            models.AnalysisHistory.application_id == app_item.id
        ).order_by(
            models.AnalysisHistory.created_at.desc(),
            models.AnalysisHistory.id.desc(),
        ).all()

        for h in histories:
            try:
                rdata = json.loads(h.report_data or "{}")
                candidate_stored = rdata.get("stored_resume_path")
                if candidate_stored:
                    cand_name = Path(candidate_stored).name
                    cand_path = (UPLOAD_DIR / cand_name).resolve()
                    if cand_path.is_relative_to(UPLOAD_DIR.resolve()) and cand_path.is_file():
                        stored_filename = cand_name
                        break
            except Exception:
                continue

    if not stored_filename:
        raise HTTPException(
            status_code=404,
            detail="Resume file not found."
        )

    # Path traversal protection
    safe_stored_name = Path(stored_filename).name
    file_path = (UPLOAD_DIR / safe_stored_name).resolve()
    if not file_path.is_relative_to(UPLOAD_DIR.resolve()) or not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Resume file not found on disk."
        )

    download_filename = app_item.resume_filename or safe_stored_name
    media_type = (
        "application/pdf"
        if download_filename.lower().endswith(".pdf")
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )

    return FileResponse(
        path=str(file_path),
        filename=download_filename,
        media_type=media_type,
    )


# ==================================================
# CORS CONFIGURATION
# ==================================================

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Shortlisted-Count"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


# ==================================================
# HOME ROUTE
# ==================================================


@app.get("/api/")
def home():
    return {"message": "Resume Skill Gap Analyzer Backend is running"}


# ==================================================
# RESUME TEXT EXTRACTION
# Supports PDF, DOCX and TXT with layout & Unicode normalization
# ==================================================


def normalize_extracted_text(text: str) -> str:
    """
    Cleans extracted resume text:
    - Resolves common typographic ligatures (fi, fl, ffi, etc.)
    - Normalizes Unicode characters via NFKC
    - Standardizes smart quotes, apostrophes, and dashes
    - Converts bullet symbols to clean newlines/spaces
    - Strips non-breaking and zero-width spaces
    - Eliminates redundant consecutive blank lines
    """
    if not text:
        return ""

    ligatures = {
        "\ufb00": "ff",
        "\ufb01": "fi",
        "\ufb02": "fl",
        "\ufb03": "ffi",
        "\ufb04": "ffl",
        "\ufb05": "ft",
        "\ufb06": "st",
    }
    for lig, rep in ligatures.items():
        text = text.replace(lig, rep)

    text = unicodedata.normalize("NFKC", text)
    text = text.translate(str.maketrans({
        "\u201c": '"', "\u201d": '"',
        "\u2018": "'", "\u2019": "'",
        "\u2013": "-", "\u2014": "-",
    }))
    text = re.sub(r"[\u2022\u2023\u25b6\u25aa\u25cf\u25cb\u2713\u2714\u2605\u2043]", "\n", text)
    text = text.replace("\xa0", " ").replace("\u200b", "").replace("\ufeff", "")

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    cleaned_lines = []
    prev_blank = False
    for line in lines:
        if line:
            cleaned_lines.append(line)
            prev_blank = False
        elif not prev_blank:
            cleaned_lines.append("")
            prev_blank = True

    return "\n".join(cleaned_lines).strip()


def extract_resume_text(filename, file_bytes):
    extension = Path(filename).suffix.lower()

    if extension == ".pdf":
        reader = PdfReader(io.BytesIO(file_bytes))
        pages_text = []
        for page in reader.pages:
            try:
                # Attempt layout mode to preserve multi-column and tabular alignment
                text = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                text = page.extract_text() or ""
            # Fall back to standard extraction if layout extraction returned empty
            if not text.strip():
                text = page.extract_text() or ""
            if text.strip():
                pages_text.append(text)

        raw_text = "\n\n".join(pages_text)
        return normalize_extracted_text(raw_text)

    elif extension == ".docx":
        document = Document(io.BytesIO(file_bytes))
        extracted_lines = []

        # 1. Extract Header text from all sections
        for section in document.sections:
            if section.header:
                for p in section.header.paragraphs:
                    text = p.text.strip()
                    if text and text not in extracted_lines:
                        extracted_lines.append(text)

        # 2. Extract Body content in document order (paragraphs and tables)
        for child in document.element.body:
            if child.tag.endswith("p"):
                p = Paragraph(child, document)
                text = p.text.strip()
                if text:
                    extracted_lines.append(text)
            elif child.tag.endswith("tbl"):
                table = Table(child, document)
                for row in table.rows:
                    row_cells = []
                    for cell in row.cells:
                        cell_text = cell.text.strip()
                        if cell_text and (not row_cells or cell_text != row_cells[-1]):
                            row_cells.append(cell_text)
                    if row_cells:
                        extracted_lines.append(" | ".join(row_cells))

        # 3. Extract Footer text from all sections
        for section in document.sections:
            if section.footer:
                for p in section.footer.paragraphs:
                    text = p.text.strip()
                    if text and text not in extracted_lines:
                        extracted_lines.append(text)

        raw_text = "\n".join(extracted_lines)
        return normalize_extracted_text(raw_text)

    elif extension == ".txt":
        raw_text = file_bytes.decode("utf-8-sig", errors="replace")
        return normalize_extracted_text(raw_text)

    return ""


# ==================================================
# SKILL EXTRACTION
# Expanded taxonomy with parent-child mappings
# ==================================================

SKILL_PATTERNS = {
    # Core Languages & Runtimes
    "python": [r"python"],
    "java": [r"java(?!\s*script\b)"],
    "c++": [r"c\+\+(?:\s*(?:11|14|17|20|23|\d{2}))?", r"cpp"],
    "javascript": [r"javascript", r"java\s*script"],
    "typescript": [
        r"typescript",
        r"type\s*script",
        r"(?:javascript|js)\s*/\s*ts\b",
        r"\bts\s*/\s*(?:javascript|js)\b",
        r"\bts\s*,\s*(?:javascript|js|react|angular|vue|node\.?js)\b",
        r"\b(?:javascript|js|react|angular|vue|node\.?js)\s*,\s*ts\b",
        r"(?:languages?|skills?|technologies)\s*:[^.\n]*?\bts\b",
    ],
    "c": [
        r"c\s+programming",
        r"c\s+language",
        r"c\s+(?:developer|programmer|engineer)",
        r"(?:ansi|embedded)\s+c\b",
        r"c99\b|c11\b|c89\b",
        r"\bc\s*(?:/|\band\b|&|,)\s*c\+\+",
        r"\bc\+\+\s*(?:/|\band\b|&|,)\s*c\b",
        r"(?:languages?|skills?|technologies)\s*:[^.\n]*?\bc\b",
        r"\bc\s*(?:,|\band\b|&)\s*(?:python|java|javascript|rust|go|golang|c#|sql)\b",
        r"\b(?:python|java|javascript|rust|go|golang|c#|sql)\s*(?:,|\band\b|&)\s*c\b",
        r"(?:experienced\s+in|skilled\s+in|proficient\s+in|knowledge\s+of)\s+c\b(?!\s+(?:section|grade|vitamin|model|option|\d))",
    ],
    "c#": [r"c#", r"c\s*sharp", r"c-sharp"],
    "go": [
        r"golang",
        r"go\s*lang",
        r"go\s+(?:programming|language)",
        r"go\s+(?:developer|engineer)",
        r"(?:languages?|skills?|technologies)\s*:[^.\n]*?\bgo\b",
        r"\bgo\s*(?:,|\band\b|&)\s*(?:python|java|c\+\+|rust|docker|kubernetes|sql)\b",
        r"\b(?:python|java|c\+\+|rust|docker|kubernetes|sql)\s*(?:,|\band\b|&)\s*go\b",
        r"(?:proficient\s+in|experience\s+with|experience\s+in|knowledge\s+of|skilled\s+in)\s+go\b(?!\s+(?:ahead|on|live|forward|to\b))",
    ],
    "rust": [r"rust", r"rust\s*lang", r"rustlang"],
    "kotlin": [r"kotlin"],
    "swift": [r"(?<!taylor\s)swift(?!\s+(?:action|response|manner|speed))"],

    # Frontend Frameworks & Libraries
    "react": [r"react(?:\.js|js)?(?!\s*[-/]?\s*native\b)"],
    "react native": [r"react\s*[-/]?\s*native\b"],
    "next.js": [r"next(?:\.js|js)", r"next\s*js"],
    "vue": [r"vue(?:\.js|js)?", r"vue\s*js"],
    "angular": [r"angular(?:\.js|js)?"],
    "redux": [r"redux", r"redux\s*toolkit"],
    "html": [r"html(?:5)?"],
    "css": [r"css(?:3)?"],
    "responsive design": [r"responsive\s+(?:design|web\s+design|ui|layout)"],
    "frontend development": [
        r"frontend(?:\s+development)?",
        r"front-end(?:\s+development)?",
        r"frontend\s+developer",
        r"front-end\s+developer",
    ],

    # Backend Frameworks & Runtimes
    "node.js": [
        r"node(?:\.js|js)",
        r"node\s+js",
        r"node\s+(?:runtime|backend|developer|server)",
    ],
    "fastapi": [r"fastapi"],
    "django": [r"django"],
    "flask": [r"flask"],
    "spring boot": [r"spring\s+boot", r"springboot"],
    "express": [r"express(?:\.js|js)?", r"express\s*js"],
    "hibernate": [r"hibernate"],
    "backend development": [
        r"backend(?:\s+development)?",
        r"back-end(?:\s+development)?",
        r"backend\s+developer",
        r"back-end\s+developer",
    ],
    "full stack": [
        r"full\s*stack(?:\s+development)?",
        r"full-stack(?:\s+development)?",
        r"full\s*stack\s+developer",
        r"full-stack\s+developer",
    ],

    # Databases
    "sql": [r"sql"],
    "mysql": [r"mysql"],
    "postgresql": [r"postgresql", r"postgres", r"postgre\s*sql"],
    "mongodb": [r"mongodb", r"mongo\s*db"],
    "redis": [r"redis"],
    "sqlite": [r"sqlite", r"sqlite3"],

    # AI, ML & Data Analysis
    "machine learning": [
        r"machine\s+learning",
        r"m\.l\.?",
        r"(?<!\d\s)(?<!\d)ml(?!\s*(?:bottle|beaker|container|liquid|water|flask|pack|capacity))",
    ],
    "deep learning": [r"deep\s+learning"],
    "artificial intelligence": [
        r"artificial\s+intelligence",
        r"a\.i\.?",
        r"\bai\b",
    ],
    "generative ai": [r"generative\s+ai", r"gen\s*ai", r"gen-ai"],
    "llm": [r"large\s+language\s+models?", r"\bllms?\b"],
    "nlp": [r"natural\s+language\s+processing", r"\bnlp\b"],
    "langchain": [r"langchain", r"lang\s*chain"],
    "tensorflow": [r"tensorflow", r"tensor\s*flow"],
    "pytorch": [r"pytorch", r"py\s*torch"],
    "data science": [
        r"data\s+science",
        r"data\s+scientist",
    ],
    "data analyst": [r"data\s+analyst"],
    "data analysis": [
        r"data\s+analysis",
        r"data\s+analytics",
    ],
    "data visualization": [r"data\s+visualization", r"data\s+visualisation"],
    "statistics": [r"statistics?", r"statistical\s+(?:analysis|modeling|methods?)"],
    "pandas": [r"pandas"],
    "numpy": [r"numpy"],
    "scikit-learn": [
        r"scikit[\s-]?learn",
        r"sklearn",
    ],
    "mlops": [r"mlops", r"ml\s*ops"],

    # DevOps, Cloud, Security & Networking
    "git": [r"git(?!\s*[-/]?\s*(?:hub|lab))"],
    "github": [r"github"],
    "docker": [r"docker"],
    "kubernetes": [r"kubernetes", r"k8s"],
    "linux": [r"linux", r"gnu\s*/\s*linux"],
    "ci/cd": [r"ci\s*/\s*cd", r"ci-cd", r"cicd", r"continuous\s+integration"],
    "jenkins": [r"jenkins"],
    "aws": [
        r"\baws\b",
        r"amazon\s+web\s+services",
    ],
    "azure": [r"azure", r"microsoft\s+azure"],
    "gcp": [r"gcp", r"google\s+cloud(?:\s+platform)?"],
    "devops": [r"devops", r"dev\s*ops"],
    "cybersecurity": [r"cybersecurity", r"cyber\s+security", r"information\s+security"],
    "network security": [r"network\s+security"],
    "networking": [r"computer\s+networks?", r"\bnetworking\b"],
    "owasp": [r"owasp(?:\s+top\s*10)?\b"],
    "siem": [r"\bsiem\b", r"security\s+information\s+and\s+event\s+management"],
    "cryptography": [r"cryptography", r"cryptographic"],

    # Architecture, APIs & Mobile
    "rest api": [
        r"rest(?:\s*[-/]?\s*ful)?\s+apis?\b",
        r"\brest(?:\s*[-/]?\s*ful)?\s+(?:web\s+)?services?\b",
        r"\brest\s*[-/]?\s*ful\b",
        r"\brest\b(?!\s+(?:assured|stop|area|room|in\s+peace))",
    ],
    "apis": [
        r"\bapis?\b(?!\s+(?:key|token|credential))",
        r"application\s+programming\s+interfaces?",
    ],
    "authentication": [r"authentication", r"\bauth0\b", r"\boauth(?:2(?:\.0)?)?\b", r"\bjwt\b"],
    "android sdk": [r"android\s+sdk\b"],
    "android studio": [r"android\s+studio\b"],
    "firebase": [r"firebase\b"],
    "oop": [r"object[\s-]oriented\s+programming", r"\boop\b", r"\boops\b"],
    "data structures": [r"data\s+structures?\b"],
    "algorithms": [r"algorithms?\b"],
    "excel": [r"microsoft\s+excel\b", r"\bexcel\b(?!\s+(?:at|in\b))"],
    "power bi": [r"power\s*bi\b", r"powerbi\b"],

    # Soft Skills & Boundary-Protected Terms
    "communication": [
        r"(?<!inter-process\s)(?<!serial\s)(?<!data\s)(?<!network\s)(?<!satellite\s)(?<!wireless\s)communication(?!\s+(?:protocol|protocols|system|systems|bus|hardware|channel|channels|tower|engineering|layer))",
        r"communicative\s+skills?",
    ],
    "problem solving": [
        r"problem[\s-]+solving",
        r"problem-solving\s+skills?",
    ],
}

PARENT_SKILL_MAP = {
    "mysql": ["sql"],
    "postgresql": ["sql"],
    "sqlite": ["sql"],
    "jenkins": ["ci/cd"],
}

# Negation detection triggers and clause boundary patterns
NEGATION_TRIGGERS = [
    r"\bno\s+(?:prior\s+|previous\s+|practical\s+|formal\s+|hands-on\s+)?(?:experience|knowledge|exposure|background|skills?)\s+(?:in|with|of)?\b",
    r"\blittle\s+(?:to|or)\s+no\s+(?:prior\s+|previous\s+|practical\s+)?(?:experience|knowledge|exposure)\s+(?:in|with|of)?\b",
    r"\bzero\s+(?:experience|knowledge|exposure)\s+(?:in|with|of)?\b",
    r"\bwithout\s+(?:any\s+)?(?:prior\s+|previous\s+)?(?:experience|knowledge|exposure|proficiency|skills?)\s+(?:in|with|of)?\b",
    r"\bnot\s+(?:proficient|experienced|familiar|skilled)\s+(?:in|with)?\b",
    r"\bnot\s+(?:yet\s+)?(?:used|worked\s+with|learned|trained\s+in)\b",
    r"\bnever\s+(?:used|worked\s+with|learned|touched|studied)\b",
    r"\bhave(?:n['’]t|\s+not)\s+(?:used|worked\s+with|learned)\b",
    r"\black(?:ing|s)?\s+(?:of\s+)?(?:experience|knowledge|familiarity)\s+(?:in|with|of)?\b",
    r"\bunfamiliar\s+with\b",
    r"\bdid(?:n['’]t|\s+not)\s+(?:use|work\s+with|learn)\b",
    r"\bdo(?:n['’]t|\s+not)\s+(?:know|use|have\s+experience\s+with)\b",
]

NEGATION_REGEX = re.compile(r"|".join(f"(?:{p})" for p in NEGATION_TRIGGERS), re.IGNORECASE)
CLAUSE_BREAK_REGEX = re.compile(
    r"[.;!?\n]|\b(?:but|however|although|yet|nevertheless|nonetheless|though)\b",
    re.IGNORECASE,
)


def is_skill_match_negated(text: str, match_start: int) -> bool:
    """
    Evaluates whether a skill keyword mention at match_start falls inside
    a negative context (e.g. 'no experience with Java', 'never worked with Docker').
    """
    lookback_window = text[max(0, match_start - 150):match_start]
    boundary_matches = list(CLAUSE_BREAK_REGEX.finditer(lookback_window))
    if boundary_matches:
        last_boundary = boundary_matches[-1].end()
        search_region = lookback_window[last_boundary:]
    else:
        search_region = lookback_window

    neg_match = list(NEGATION_REGEX.finditer(search_region))
    if not neg_match:
        return False

    last_neg = neg_match[-1]
    between = search_region[last_neg.end():]
    words_between = re.findall(r"\b\w+\b", between)
    if len(words_between) > 12:
        return False

    return True


def extract_skills(text, check_negation: bool = True):
    if not text:
        return []

    normalized_text = normalize_extracted_text(text).lower()

    found_skills = []

    for skill, patterns in SKILL_PATTERNS.items():
        for pattern in patterns:
            # Prevent accidental matches inside larger words.
            full_pattern = r"(?<![a-z0-9])" + pattern + r"(?![a-z0-9])"

            matches = list(re.finditer(full_pattern, normalized_text))
            if not matches:
                continue

            if check_negation:
                # Skill is accepted if at least one mention is non-negated
                has_positive_mention = any(
                    not is_skill_match_negated(normalized_text, m.start())
                    for m in matches
                )
                if has_positive_mention:
                    found_skills.append(skill)
                    break
            else:
                found_skills.append(skill)
                break

    # Apply parent-skill mappings (e.g., MySQL, PostgreSQL, SQLite satisfy SQL)
    for skill in list(found_skills):
        for parent in PARENT_SKILL_MAP.get(skill, []):
            if parent not in found_skills:
                found_skills.append(parent)

    return found_skills


# ==================================================
# TF-IDF AND COSINE SIMILARITY
# ==================================================


def calculate_similarity(resume_text, job_description):
    resume_text = (resume_text or "").strip()
    job_description = (job_description or "").strip()

    if not resume_text or not job_description:
        return 0.0

    documents = [resume_text, job_description]
    vectorizer = TfidfVectorizer(stop_words="english")

    try:
        tfidf_matrix = vectorizer.fit_transform(documents)

        similarity = cosine_similarity(
            tfidf_matrix[0:1],
            tfidf_matrix[1:2],
        )[
            0
        ][0]

        return round(float(similarity) * 100, 2)

    except ValueError:
        # Handles empty vocabulary or text without usable terms.
        return 0.0


# ==================================================
# SKILL PRIORITY & SECTION PARSING
# ==================================================

HIGH_PRIORITY = {
    "python",
    "sql",
    "machine learning",
    "artificial intelligence",
    "data analysis",
    "pandas",
    "numpy",
    "scikit-learn",
    "fastapi",
    "django",
    "flask",
    "rest api",
    "deep learning",
    "tensorflow",
    "pytorch",
    "generative ai",
    "llm",
    "nlp",
}

MEDIUM_PRIORITY = {
    # Existing
    "mysql",
    "mongodb",
    "javascript",
    "react",
    "docker",
    "aws",
    # Databases
    "postgresql",
    "redis",
    "sqlite",
    # Languages
    "typescript",
    "c",
    "c++",
    "c#",
    "go",
    "rust",
    "kotlin",
    "swift",
    # DevOps & Cloud
    "devops",
    "kubernetes",
    "linux",
    "ci/cd",
    "jenkins",
    "azure",
    "gcp",
    # Frameworks & runtimes
    "node.js",
    "next.js",
    "vue",
    "angular",
    "spring boot",
    "express",
    "hibernate",
    "redux",
    "react native",
    # Architecture, APIs & Mobile
    "apis",
    "authentication",
    "responsive design",
    "android sdk",
    "android studio",
    "firebase",
    "oop",
    "data structures",
    "algorithms",
    "excel",
    "power bi",
    "statistics",
    "data visualization",
    "langchain",
    "mlops",
    # Core domains & Security
    "data science",
    "data analyst",
    "cybersecurity",
    "network security",
    "networking",
    "owasp",
    "siem",
    "cryptography",
    "backend development",
    "frontend development",
    "full stack",
}


def extract_custom_job_skills(required_skills_text: str) -> list[str]:
    """
    Extracts structured skills from a comma-separated required_skills field,
    preserving unrecognized skill tokens instead of silently dropping them.
    """
    if not required_skills_text:
        return []

    tokens = [t.strip() for t in re.split(r"[,;\n]+", required_skills_text) if t.strip()]
    extracted: list[str] = []
    for tok in tokens:
        known = extract_skills(tok, check_negation=True)
        if known:
            extracted.extend(known)
        else:
            cleaned = normalize_extracted_text(tok).lower().strip()
            if cleaned and len(cleaned) <= 60:
                extracted.append(cleaned)
    return list(dict.fromkeys(extracted))


def parse_job_skills(
    job_description: str,
    required_skills_text: str | None = None,
) -> tuple[list[str], list[str]]:
    """
    Parses required and preferred/optional skills from a job description and
    optional structured required_skills field.
    If preferred/optional sections exist, partitions the skills accordingly.
    Skills before an explicit Required heading inside job_description are kept
    when no explicit Required heading appears in job_description itself, ensuring
    description skills are not discarded before a synthetic Required skills marker.
    """
    final_req: list[str] = []
    final_pref: list[str] = []

    if job_description:
        section_pattern = re.compile(
            r"(?:^|\n)\s*(?:[-*#_ ]*)\s*(?P<heading>"
            r"preferred\s+skills?|preferred\s+qualifications?|preferred|nice\s+to\s+have|good\s+to\s+have|"
            r"optional\s+skills?|optional|bonus|plus|desired\s+skills?|additional\s+skills?|"
            r"required\s+skills?|requirements?|must\s+have|minimum\s+qualifications?|essential\s+skills?|core\s+skills?|basic\s+qualifications?"
            r")\s*[:\n]",
            re.IGNORECASE,
        )

        matches = list(section_pattern.finditer(job_description))
        if not matches:
            final_req = extract_skills(job_description, check_negation=True)
        else:
            sections: list[tuple[str, str]] = []
            pref_heading_regex = re.compile(
                r"preferred|nice\s+to\s+have|good\s+to\s+have|optional|bonus|plus|desired|additional",
                re.IGNORECASE,
            )

            has_explicit_req_heading = any(
                not pref_heading_regex.search(m.group("heading"))
                for m in matches
            )

            first_start = matches[0].start()
            if first_start > 0 and not has_explicit_req_heading:
                sections.append(("req", job_description[:first_start]))

            for i, m in enumerate(matches):
                heading = m.group("heading")
                start = m.end()
                end = matches[i + 1].start() if i + 1 < len(matches) else len(job_description)
                section_text = job_description[start:end]

                sec_type = "pref" if pref_heading_regex.search(heading) else "req"
                sections.append((sec_type, section_text))

            req_text = "\n".join(t for st, t in sections if st == "req")
            pref_text = "\n".join(t for st, t in sections if st == "pref")

            raw_req_skills = extract_skills(req_text, check_negation=True)
            raw_pref_skills = extract_skills(pref_text, check_negation=True)

            final_req = list(raw_req_skills)
            final_pref = [s for s in raw_pref_skills if s not in final_req]

            if not final_pref and not final_req:
                final_req = extract_skills(job_description, check_negation=True)

    if required_skills_text:
        explicit_req = extract_custom_job_skills(required_skills_text)
        final_req = list(dict.fromkeys(explicit_req + final_req))
        final_pref = [s for s in final_pref if s not in final_req]

    return list(dict.fromkeys(final_req)), list(dict.fromkeys(final_pref))


def calculate_match_score(
    required_skills: list[str],
    preferred_skills: list[str],
    resume_skills: list[str],
) -> tuple[float, list[str], list[str], list[str], list[str]]:
    """
    Computes transparent, un-inflated skill match score.
    When both required and preferred skills are present:
      match_score = (0.80 * (matched_req / total_req) + 0.20 * (matched_pref / total_pref)) * 100
    When only required skills are present (standard backward-compatible case):
      match_score = (matched_req / total_req) * 100
    Returns:
      (match_score, matched_req, missing_req, matched_pref, missing_pref)
    """
    matched_req = [s for s in required_skills if s in resume_skills]
    missing_req = [s for s in required_skills if s not in resume_skills]

    matched_pref = [s for s in preferred_skills if s in resume_skills]
    missing_pref = [s for s in preferred_skills if s not in resume_skills]

    nr = len(required_skills)
    np_ = len(preferred_skills)

    if nr > 0 and np_ > 0:
        req_ratio = len(matched_req) / nr
        pref_ratio = len(matched_pref) / np_
        score = round((0.80 * req_ratio + 0.20 * pref_ratio) * 100, 2)
    elif nr > 0:
        score = round((len(matched_req) / nr) * 100, 2)
    elif np_ > 0:
        score = round((len(matched_pref) / np_) * 100, 2)
    else:
        score = 0.0

    return score, matched_req, missing_req, matched_pref, missing_pref


# ==================================================
# RESUME ANALYSIS API
# POST /api/analyze
# ==================================================


def ensure_utc_datetime(dt):
    if dt is None:
        return None
    if getattr(dt, "tzinfo", None) is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@app.post("/api/analyze")
async def analyze_resume(
    request: Request,
    background_tasks: BackgroundTasks,
    resume: UploadFile = File(...),
    job_id: int = Form(...),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    enforce_rate_limit(request, "resume analysis", *RATE_LIMIT_ANALYZE)
    request_started_at = models.utc_now()
    # Get selected active job from an approved company
    job = (
        db.query(models.Job)
        .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
        .filter(
            models.Job.id == job_id,
            models.Job.is_active == True,
            models.CompanyProfile.verification_status == "approved",
        )
        .first()
    )

    if not job:
        raise HTTPException(
            status_code=404,
            detail="Selected job not found or inactive."
        )

    # Detach and copy required job fields before heavy processing
    target_job_id = job.id
    target_job_title = job.title
    job_description = (
        f"{job.description}\n"
        f"Required skills: {job.required_skills or ''}"
    )

    # Close initial read transaction immediately so connection holds zero locks
    # during file parsing, skill extraction, ML scoring, and file I/O
    db.rollback()

    if not resume.filename:
        raise HTTPException(
            status_code=400,
            detail="Please upload a file.",
        )

    safe_filename = Path(resume.filename).name
    extension = Path(safe_filename).suffix.lower()

    if extension not in {".pdf", ".docx"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Upload PDF or DOCX.",
        )

    file_bytes = await resume.read(MAX_RESUME_SIZE + 1)

    if len(file_bytes) > MAX_RESUME_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Resume file is too large. Maximum allowed size is 5 MB.",
        )

    if not file_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty.",
        )

    if extension == ".pdf" and not file_bytes.startswith(b"%PDF"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF file. Header signature does not match PDF format.",
        )
    elif extension == ".docx" and not file_bytes.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=400,
            detail="Invalid DOCX file. Header signature does not match DOCX format.",
        )

    try:
        resume_text = extract_resume_text(
            resume.filename,
            file_bytes,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Could not read this file. Check that it is a valid document.",
        ) from exc

    if not resume_text.strip():
        raise HTTPException(
            status_code=400,
            detail="No readable text found. Scanned PDFs may require OCR.",
        )

    # Extract resume and job description skills (with negation handling).
    resume_skills = extract_skills(resume_text, check_negation=True)

    # Parse job description and structured required_skills separately so skills in
    # job.description are preserved while respecting explicit Required/Preferred sections.
    required_skills, preferred_skills = parse_job_skills(
        job.description or "",
        job.required_skills or "",
    )
    jd_skills = list(dict.fromkeys(required_skills + preferred_skills))

    # Match any uncatalogued custom skills directly against normalized resume text
    normalized_resume_lower = normalize_extracted_text(resume_text).lower()
    for jd_skill in jd_skills:
        if jd_skill not in SKILL_PATTERNS and jd_skill not in resume_skills:
            custom_pat = r"(?<![a-z0-9])" + re.escape(jd_skill) + r"(?![a-z0-9])"
            matches = list(re.finditer(custom_pat, normalized_resume_lower))
            if matches and any(not is_skill_match_negated(normalized_resume_lower, m.start()) for m in matches):
                resume_skills.append(jd_skill)

    # Calculate text similarity.
    similarity_score = calculate_similarity(
        resume_text,
        job_description,
    )

    # Calculate match score transparently separating required and preferred skills
    match_score, matched_req, missing_req, matched_pref, missing_pref = calculate_match_score(
        required_skills,
        preferred_skills,
        resume_skills,
    )

    # Consolidated matched and missing skills (deduplicated, required first)
    matched_skills = list(dict.fromkeys(matched_req + matched_pref))
    missing_skills = list(dict.fromkeys(missing_req + missing_pref))

    # Assign priority to missing skills: required -> High/Medium, preferred -> Low
    skills_to_improve = []
    for skill in missing_req:
        if skill in HIGH_PRIORITY:
            priority = "High"
        elif skill in MEDIUM_PRIORITY:
            priority = "Medium"
        else:
            priority = "Medium"

        skills_to_improve.append(
            {
                "skill": skill,
                "priority": priority,
            }
        )

    for skill in missing_pref:
        skills_to_improve.append(
            {
                "skill": skill,
                "priority": "Low",
            }
        )

    # Generate suggestions distinguishing required from preferred
    suggestions = [
        f"Consider learning required skill {skill} to better match the job requirements."
        for skill in missing_req
    ] + [
        f"Consider learning preferred skill {skill} to further strengthen your profile."
        for skill in missing_pref
    ]

    # ai_analysis preserved as None for backward-compatible response schema
    ai_analysis = None

    # Overall score: 70% skill match + 30% similarity.
    overall_score = round(
        match_score * 0.70 + similarity_score * 0.30,
        2,
    )

    # Prepare the same feature names expected by the model.
    ml_features = pd.DataFrame(
        [
            [
                match_score,
                similarity_score,
                len(resume_text),
                len(job_description),
            ]
        ],
        columns=[
            "skill_match",
            "text_similarity",
            "resume_length",
            "jd_length",
        ],
    )

        # Run ML prediction safely.
    try:
        ml_predicted_score = float(ml_model.predict(ml_features)[0])

        ml_predicted_score = round(
            max(0.0, min(100.0, ml_predicted_score)),
            2,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                "ML prediction failed. Check the saved model "
                "and its expected features."
            ),
        ) from exc

    expected_questions = get_expected_verification_questions(matched_skills)

    # Secure resume storage on disk for this request
    stored_resume_filename = f"{uuid.uuid4().hex}{extension}"
    storage_path = UPLOAD_DIR / stored_resume_filename
    newly_created_storage_path: Path | None = None
    try:
        with open(storage_path, "xb") as f:
            newly_created_storage_path = storage_path
            f.write(file_bytes)
            f.flush()
    except Exception as write_exc:
        if newly_created_storage_path is not None:
            try:
                resolved_new = newly_created_storage_path.resolve()
                if (
                    resolved_new.is_file()
                    and resolved_new.is_relative_to(UPLOAD_DIR.resolve())
                    and resolved_new.name == storage_path.name
                ):
                    resolved_new.unlink()
            except Exception:
                pass
            newly_created_storage_path = None
        raise HTTPException(
            status_code=500,
            detail="Could not save the uploaded resume file.",
        ) from write_exc

    # Standalone Resume Analysis Persistence (decoupled from Job Applications)
    max_db_retries = 5
    base_retry_delay = 0.05
    history: models.AnalysisHistory | None = None

    try:
        for attempt in range(max_db_retries):
            try:
                # Cross-process mutual exclusion via SQLite RESERVED write lock
                if engine.dialect.name == "sqlite":
                    db.execute(text("BEGIN IMMEDIATE"))

                # Verify active job from approved company still exists under the write lock
                active_job = (
                    db.query(models.Job)
                    .join(models.CompanyProfile, models.Job.company_id == models.CompanyProfile.id)
                    .filter(
                        models.Job.id == target_job_id,
                        models.Job.is_active == True,
                        models.CompanyProfile.verification_status == "approved",
                    )
                    .with_for_update()
                    .first()
                )
                if not active_job:
                    db.rollback()
                    raise HTTPException(
                        status_code=404,
                        detail="Selected job not found or inactive.",
                    )

                report_data = {
                    "job_id": target_job_id,
                    "resume_skills": resume_skills,
                    "jd_skills": jd_skills,
                    "required_skills": required_skills,
                    "preferred_skills": preferred_skills,
                    "matched_skills": matched_skills,
                    "missing_skills": missing_skills,
                    "matched_required_skills": matched_req,
                    "missing_required_skills": missing_req,
                    "matched_preferred_skills": matched_pref,
                    "missing_preferred_skills": missing_pref,
                    "skills_to_improve": skills_to_improve,
                    "suggestions": suggestions,
                    "ai_analysis": ai_analysis,
                    "expected_questions": expected_questions,
                    "stored_resume_path": stored_resume_filename,
                }

                history = models.AnalysisHistory(
                    user_id=current_user.id,
                    application_id=None,
                    resume_filename=safe_filename,
                    job_title=target_job_title,
                    match_score=match_score,
                    similarity_score=similarity_score,
                    overall_score=overall_score,
                    ml_predicted_score=ml_predicted_score,
                    report_data=json.dumps(report_data),
                )

                db.add(history)
                db.commit()
                db.refresh(history)
                break
            except OperationalError as op_exc:
                db.rollback()
                is_busy = any(
                    term in str(op_exc).lower()
                    for term in ("database is locked", "busy", "cannot start a transaction")
                )
                if is_busy and attempt < max_db_retries - 1:
                    sleep_interval = base_retry_delay * (2 ** attempt) + random.uniform(0.01, 0.03)
                    time.sleep(sleep_interval)
                    continue
                raise HTTPException(
                    status_code=503,
                    detail="Database is busy under concurrent load. Please retry.",
                ) from op_exc
    except Exception as exc:
        db.rollback()
        # Safely delete ONLY the newly created resume file belonging to this request
        if newly_created_storage_path is not None:
            try:
                resolved_path = newly_created_storage_path.resolve()
                if (
                    resolved_path.is_file()
                    and resolved_path.is_relative_to(UPLOAD_DIR.resolve())
                    and resolved_path.name == newly_created_storage_path.name
                ):
                    resolved_path.unlink()
            except Exception:
                # Handle cleanup errors without hiding the original database exception
                pass
        if isinstance(exc, HTTPException):
            raise exc
        raise HTTPException(
            status_code=500,
            detail="Could not save the analysis history.",
        ) from exc
    return {
        "message": "Resume analysis completed successfully",
        "history_id": history.id,
        "filename": safe_filename,
        "resume_skills": resume_skills,
        "jd_skills": jd_skills,
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "skills_to_improve": skills_to_improve,
        "suggestions": suggestions,
        "ai_analysis": ai_analysis,
        "match_score": match_score,
        "similarity_score": similarity_score,
        "overall_score": overall_score,
        "ml_predicted_score": ml_predicted_score,
        "expected_questions": expected_questions,
        "verification_questions": expected_questions,
        "verification_status": "available" if expected_questions else "not_available",
    }

# ==================================================
# SKILL VERIFICATION RULES
# All 10 original questions preserved
# ==================================================

VERIFICATION_RULES = {
    "What is the difference between a list and a tuple in Python?": {
        "keywords": ["list", "tuple", "mutable", "immutable"],
        "required": 2,
        "anchors": {"list", "tuple"},
        "min_core": 2,
        "sample_answer": (
            "A list is mutable, meaning its contents can change, "
            "while a tuple is immutable."
        ),
    },
    "What are functions used for in Python?": {
        "keywords": ["function", "reusable", "code", "task"],
        "required": 2,
        "anchors": {"function"},
        "min_core": 1,
        "sample_answer": (
            "Functions organize code into reusable blocks "
            "that perform specific tasks."
        ),
    },
    "What is the difference between a class and an object in Java?": {
        "keywords": ["class", "object", "blueprint", "instance"],
        "required": 2,
        "anchors": {"class", "object"},
        "min_core": 2,
        "sample_answer": (
            "A class is a blueprint, while an object is " "an instance of that class."
        ),
    },
    "What is the difference between let, const and var in JavaScript?": {
        "keywords": ["let", "const", "var", "scope", "reassignment"],
        "required": 2,
        "anchors": {"let", "const", "var"},
        "min_core": 1,
        "sample_answer": (
            "Let and const are block-scoped, while var is "
            "function-scoped. Const prevents reassignment."
        ),
    },
    "What is the purpose of semantic HTML?": {
        "keywords": [
            "semantic",
            "meaning",
            "structure",
            "accessibility",
        ],
        "required": 3,
        "anchors": {"semantic"},
        "min_core": 2,
        "sample_answer": (
            "Semantic HTML uses meaningful elements such as header, "
            "nav and main to describe page structure. It improves "
            "accessibility, readability and SEO."
        ),
    },
    "What is the difference between Flexbox and CSS Grid?": {
        "keywords": [
            "flexbox",
            "grid",
            "one-dimensional",
            "two-dimensional",
            "row",
            "column",
        ],
        "required": 4,
        "anchors": {"flexbox", "grid"},
        "min_core": 2,
        "sample_answer": (
            "Flexbox is mainly one-dimensional and arranges items "
            "in a row or column. CSS Grid is two-dimensional and "
            "arranges items in rows and columns."
        ),
    },
    "What is the difference between supervised and unsupervised learning?": {
        "keywords": [
            "supervised",
            "unsupervised",
            "labeled",
            "unlabeled",
        ],
        "required": 2,
        "anchors": {"supervised", "unsupervised"},
        "min_core": 2,
        "sample_answer": (
            "Supervised learning uses labeled data, while "
            "unsupervised learning finds patterns in unlabeled data."
        ),
    },
    "What is Artificial Intelligence?": {
        "keywords": [
            "artificial intelligence",
            "machine",
            "human",
            "intelligence",
        ],
        "required": 2,
        "anchors": {"artificial intelligence", "intelligence"},
        "min_core": 1,
        "sample_answer": (
            "Artificial Intelligence enables machines to perform "
            "tasks that typically require human intelligence."
        ),
    },
    "What is the purpose of Git in software development?": {
        "keywords": ["git", "version", "control", "code"],
        "required": 2,
        "anchors": {"git"},
        "min_core": 1,
        "sample_answer": (
            "Git is a version control system that tracks code "
            "changes and helps developers collaborate."
        ),
    },
    "What is GitHub used for?": {
        "keywords": [
            "github",
            "repository",
            "code",
            "collaboration",
        ],
        "required": 2,
        "anchors": {"github"},
        "min_core": 1,
        "sample_answer": (
            "GitHub hosts Git repositories and supports code "
            "sharing, collaboration and project management."
        ),
    },
    "What does git commit do?": {
        "keywords": [
            "git commit",
            "staged changes",
            "local repository",
            "snapshot",
            "commit message",
        ],
        "required": 3,
        "anchors": {"git commit"},
        "min_core": 2,
        "sample_answer": (
            "Git commit saves staged changes in the local repository. "
            "It creates a snapshot of the changes with a commit message "
            "and helps track project history."
        ),
    },
    "What is a Git repository?": {
        "keywords": ["repository", "project", "files", "history", "commits"],
        "required": 3,
        "anchors": {"repository"},
        "min_core": 2,
        "sample_answer": (
            "A Git repository stores project files and their version history. "
            "It tracks changes through commits."
        ),
    },
    "What is the difference between shallow copy and deep copy?": {
        "keywords": ["shallow copy", "deep copy", "references", "nested", "independent"],
        "required": 3,
        "anchors": {"shallow copy", "deep copy"},
        "min_core": 2,
        "sample_answer": (
            "A shallow copy creates a new outer object but shares references "
            "to nested objects. A deep copy recursively copies nested objects."
        ),
    },
    "How do you resolve a merge conflict?": {
        "keywords": ["merge conflict", "branches", "resolve", "changes", "commit"],
        "required": 3,
        "anchors": {"merge conflict"},
        "min_core": 2,
        "sample_answer": (
            "A merge conflict occurs when branches have conflicting changes. "
            "Review the changes, resolve conflicts, stage the files and commit."
        ),
    },
    "What are metaclasses in Python and when would you use them?": {
        "keywords": ["metaclass", "class creation", "type", "create", "customize"],
        "required": 3,
        "anchors": {"metaclass"},
        "min_core": 2,
        "sample_answer": (
            "A metaclass is a class that defines how other classes are created. "
            "It is used to customize class creation and enforce class-level rules."
        ),
    },
    "What are variables in Python?": {
        "keywords": ["variables", "values", "store", "data", "assignment"],
        "required": 3,
        "anchors": {"variables"},
        "min_core": 2,
        "sample_answer": (
            "Variables are named references used to store data values. "
            "Python automatically determines the data type when a value is assigned."
        ),
    },
    "What is the difference between a list comprehension and a generator?": {
        "keywords": ["list comprehension", "generator", "list", "memory", "lazy evaluation"],
        "required": 3,
        "anchors": {"list comprehension", "generator"},
        "min_core": 2,
        "sample_answer": (
            "A list comprehension creates a complete list in memory, while "
            "a generator produces values one at a time using lazy evaluation."
        ),
    },
    "How does memory management and garbage collection work in Python?": {
        "keywords": ["memory", "heap", "reference counting", "garbage collection", "cyclic"],
        "required": 3,
        "anchors": {"garbage collection"},
        "min_core": 2,
        "sample_answer": (
            "Python manages memory using a private heap and reference counting. "
            "Its garbage collector detects and removes unreachable objects and reference cycles."
        ),
    },
    "What is the difference between git merge and git rebase?": {
        "keywords": [
            "git merge",
            "git rebase",
            "branches",
            "merge commit",
            "history",
            "linear history"
        ],
        "required": 4,
        "anchors": {"git merge", "git rebase"},
        "min_core": 2,
        "sample_answer": (
            "Git merge combines changes from two branches and preserves "
            "their history, sometimes creating a merge commit. Git rebase "
            "reapplies commits onto another branch and creates a linear "
            "history by rewriting commit history."
        ),
    },
    # Phase 2D: Expanded 10 Core Skills
    "What is the difference between WHERE and HAVING in SQL?": {
        "keywords": ["where", "having", "group by", "aggregate"],
        "required": 3,
        "anchors": {"where", "having"},
        "min_core": 1,
        "sample_answer": (
            "WHERE filters rows before grouping occurs, while HAVING filters "
            "aggregated groups created by GROUP BY."
        ),
    },
    "What is the difference between state and props in React?": {
        "keywords": ["state", "props", "mutable", "immutable", "parent"],
        "required": 3,
        "anchors": {"state", "props"},
        "min_core": 2,
        "sample_answer": (
            "Props are immutable arguments passed down from a parent component, "
            "while state is local and mutable data managed within the component."
        ),
    },
    "What is the difference between a Docker image and a Docker container?": {
        "keywords": ["image", "container", "blueprint", "instance", "running"],
        "required": 3,
        "anchors": {"image", "container"},
        "min_core": 2,
        "sample_answer": (
            "A Docker image is a read-only template or blueprint, while a "
            "Docker container is a running instance of that image."
        ),
    },
    "What is the difference between AWS EC2 and AWS S3?": {
        "keywords": ["ec2", "s3", "compute", "storage"],
        "required": 3,
        "anchors": {"ec2", "s3"},
        "min_core": 2,
        "sample_answer": (
            "AWS EC2 provides scalable compute capacity through virtual servers, "
            "while AWS S3 is an object storage service designed for storing and retrieving files."
        ),
    },
    "What is the difference between stack and heap memory in C++?": {
        "keywords": ["stack", "heap", "automatic", "dynamic"],
        "required": 3,
        "anchors": {"stack", "heap"},
        "min_core": 1,
        "sample_answer": (
            "Stack memory uses automatic allocation for local variables with "
            "fast cleanup, while heap memory provides dynamic allocation managed via new and delete."
        ),
    },
    "What is the difference between an interface and a type alias in TypeScript?": {
        "keywords": ["interface", "type", "declaration merging", "union"],
        "required": 3,
        "anchors": {"interface", "type"},
        "min_core": 1,
        "sample_answer": (
            "Interfaces support declaration merging and can be extended multiple times, "
            "while type aliases can represent union types and primitives directly."
        ),
    },
    "How does FastAPI use Pydantic for request validation?": {
        "keywords": ["pydantic", "type hints", "validation", "schema"],
        "required": 2,
        "anchors": {"pydantic"},
        "min_core": 1,
        "sample_answer": (
            "FastAPI uses Pydantic models and Python type hints to perform automatic "
            "request data validation, type coercion, and OpenAPI schema generation."
        ),
    },
    "What is the purpose of Django ORM and migrations?": {
        "keywords": ["orm", "database", "migrations", "models"],
        "required": 3,
        "anchors": {"orm", "migrations"},
        "min_core": 1,
        "sample_answer": (
            "Django ORM maps Python model classes to database tables, while "
            "migrations propagate and version-control model schema changes into the database."
        ),
    },
    "Explain the Node.js event-driven, non-blocking I/O model.": {
        "keywords": ["event loop", "asynchronous", "single threaded", "callbacks"],
        "required": 2,
        "anchors": {"event loop"},
        "min_core": 1,
        "sample_answer": (
            "Node.js runs a single-threaded event loop that handles I/O operations "
            "asynchronously without blocking the main execution thread."
        ),
    },
    "What is the difference between a relational database and MongoDB?": {
        "keywords": ["nosql", "documents", "collections", "schema"],
        "required": 2,
        "anchors": {"documents", "nosql"},
        "min_core": 1,
        "sample_answer": (
            "Relational databases use rigid tables with rows and columns, whereas "
            "MongoDB is a NoSQL document database that stores data in flexible, "
            "schema-free JSON-like documents within collections."
        ),
    },
}

# Keep the original lowercase variable name available as well.
verification_rules = VERIFICATION_RULES

QUESTION_TO_SKILL = {
    "What is the difference between a list and a tuple in Python?": "python",
    "What are variables in Python?": "python",
    "What are functions used for in Python?": "python",
    "What is the difference between shallow copy and deep copy?": "python",
    "What is the difference between a list comprehension and a generator?": "python",
    "How does memory management and garbage collection work in Python?": "python",
    "What are metaclasses in Python and when would you use them?": "python",
    "What is the difference between a class and an object in Java?": "java",
    "What is the difference between let, const and var in JavaScript?": "javascript",
    "What is the purpose of semantic HTML?": "html",
    "What is the difference between Flexbox and CSS Grid?": "css",
    "What is the difference between supervised and unsupervised learning?": "machine learning",
    "What is Artificial Intelligence?": "artificial intelligence",
    "What is the purpose of Git in software development?": "git",
    "What is a Git repository?": "git",
    "What does git commit do?": "git",
    "How do you resolve a merge conflict?": "git",
    "What is the difference between git merge and git rebase?": "git",
    "What is GitHub used for?": "github",
    # Phase 2D: Expanded 10 Core Skills
    "What is the difference between WHERE and HAVING in SQL?": "sql",
    "What is the difference between state and props in React?": "react",
    "What is the difference between a Docker image and a Docker container?": "docker",
    "What is the difference between AWS EC2 and AWS S3?": "aws",
    "What is the difference between stack and heap memory in C++?": "c++",
    "What is the difference between an interface and a type alias in TypeScript?": "typescript",
    "How does FastAPI use Pydantic for request validation?": "fastapi",
    "What is the purpose of Django ORM and migrations?": "django",
    "Explain the Node.js event-driven, non-blocking I/O model.": "node.js",
    "What is the difference between a relational database and MongoDB?": "mongodb",
}

SKILL_TO_VERIFIED_QUESTIONS = {}
for _q, _s in QUESTION_TO_SKILL.items():
    SKILL_TO_VERIFIED_QUESTIONS.setdefault(_s, []).append(_q)


def get_expected_verification_questions(matched_skills: list[str]) -> list[str]:
    if not matched_skills:
        return []

    gradable_skills = [
        s for s in matched_skills if s in SKILL_TO_VERIFIED_QUESTIONS
    ]
    if not gradable_skills:
        return []

    expected = []
    used = set()
    for idx in range(5):
        skill = gradable_skills[idx % len(gradable_skills)]
        avail = [q for q in SKILL_TO_VERIFIED_QUESTIONS[skill] if q not in used]
        if avail:
            q = avail[0]
            used.add(q)
            expected.append(q)

    return expected


# ==================================================
# VERIFICATION HELPERS & SCORING GUARDS
# ==================================================

KEYWORD_ALIASES = {
    # HTML / Web
    "semantic": ["meaningful", "meaningful elements"],
    "meaning": ["meaningful", "purpose"],
    "structure": ["page structure", "html structure"],
    "accessibility": ["accessible", "screen readers", "a11y"],
    "readability": ["readable"],
    "seo": ["search engine optimization"],
    "flexbox": ["flexible box"],
    "grid": ["css grid", "grid layout"],
    "one-dimensional": ["one dimensional", "1-dimensional", "1 dimensional", "1d", "single dimension"],
    "two-dimensional": ["two dimensional", "2-dimensional", "2 dimensional", "2d", "both dimensions", "two dimensions"],
    # JavaScript
    "scope": ["scoped", "scoping", "block scope", "function scope", "block-scoped", "function-scoped"],
    "reassignment": [
        "reassign", "reassigned", "reassigning", "re-assignment",
        "cannot be reassigned", "prevent reassignment", "prevents reassignment", "reassignable"
    ],
    # Python Mutability (tightened: removed bare 'constant', 'fixed', 'read only')
    "mutable": ["can be changed", "changeable", "can change", "modifiable", "can be modified", "modified in place", "modified in-place"],
    "immutable": [
        "cannot be changed", "cannot change", "unchangeable", "unmodifiable",
        "cannot be modified", "cannot modify",
        "read-only object", "read-only collection", "read-only data", "read-only structure",
        "constant values", "constant data", "fixed values", "fixed contents"
    ],
    # Python Core & Memory (tightened: removed 'generator expression' and 'yield' from lazy evaluation)
    "reusable": ["reuse", "reusability", "used multiple times"],
    "task": ["specific task", "tasks", "operations", "specific job"],
    "lazy evaluation": [
        "on demand", "evaluated on demand", "evaluated when needed", "evaluates on demand",
        "computed on demand", "values on demand", "lazy loading", "lazily evaluated"
    ],
    "garbage collection": ["garbage collector", "gc"],
    "cyclic": ["cycles", "reference cycles", "cyclic references", "circular references"],
    "reference counting": ["ref count", "reference count", "ref counting"],
    "class creation": ["creating classes", "class construction", "instantiating classes"],
    "create": ["creation", "created", "creating", "defines how"],
    "customize": ["customizing", "customization", "enforce rules", "custom rules"],
    "independent": ["separate copy", "isolated", "independent copy", "independent objects"],
    "values": ["value", "data values"],
    "assignment": ["assigned", "assigning", "assign"],
    # Java (tightened: removed 'prototype')
    "blueprint": ["template", "schema", "design plan", "architectural blueprint"],
    "instance": ["instantiation", "instantiated object", "concrete object"],
    # AI / ML
    "artificial intelligence": ["ai", "a.i.", "a.i"],
    "machine learning": ["ml", "m.l.", "m.l"],
    "labeled": ["annotated", "ground truth", "tagged", "labels"],
    "unlabeled": ["unannotated", "without labels", "untagged", "no labels"],
    # Git (tightened: removed bare 'linear')
    "staged changes": ["staging area", "index", "staged files", "git add"],
    "commit message": ["commit description", "log message"],
    "linear history": [
        "straight line history", "linear commit history", "linear git history", "flat history", "no merge commits"
    ],
    "merge commit": ["merge commits", "3-way merge", "three-way merge"],
    # SQL
    "where": ["where clause", "filter rows", "row level", "row-level filter"],
    "having": ["having clause", "filter groups", "group level", "group-level filter"],
    "group by": ["grouping", "grouped rows", "groups"],
    "aggregate": ["aggregates", "aggregate function", "aggregate functions", "aggregation", "sum", "count", "avg"],
    # React
    "state": ["component state", "local state"],
    "props": ["properties", "component props"],
    "parent": ["parent component", "passed down", "passed from parent"],
    # Docker
    "image": ["docker image", "read only template", "static snapshot"],
    "container": ["docker container", "running container"],
    "running": ["runtime", "executing", "running process"],
    # AWS
    "ec2": ["elastic compute cloud", "amazon ec2"],
    "s3": ["simple storage service", "amazon s3"],
    "compute": ["virtual server", "virtual machine", "instances", "virtual instances", "processing"],
    "storage": ["object storage", "buckets", "file storage", "storing objects", "data storage"],
    # C++
    "stack": ["stack memory", "call stack"],
    "dynamic": ["dynamic allocation", "dynamically allocated", "new and delete", "runtime allocation", "manual allocation"],
    "automatic": ["automatic allocation", "automatically deallocated", "stack allocated", "scope based", "local variables"],
    # TypeScript
    "interface": ["typescript interface", "interfaces"],
    "declaration merging": ["merged", "merging", "extendable", "extends", "declaration merge"],
    "union": ["unions", "union types", "primitive types", "tuples"],
    # FastAPI & Pydantic
    "pydantic": ["pydantic model", "pydantic models", "basemodel"],
    "type hints": ["type annotations", "python types", "type declarations"],
    "validation": ["validates", "data validation", "request validation", "parsing", "data parsing"],
    "schema": ["data schema", "openapi schema", "json schema", "schemas", "data models", "schemaless", "flexible schema", "dynamic schema", "schema free"],
    # Django
    "orm": ["object relational mapping", "object relational mapper", "django orm"],
    "database": ["database tables", "sql queries", "database schema"],
    "migrations": ["migration files", "schema changes", "makemigrations", "migrate"],
    "models": ["model classes", "data models", "python models"],
    # Node.js
    "event loop": ["node event loop", "libuv event loop"],
    "asynchronous": ["async", "non-blocking", "non blocking", "asynchronously"],
    "single threaded": ["single thread", "single-thread", "one thread"],
    "callbacks": ["callback", "promises", "event emitter", "async await"],
    # MongoDB
    "nosql": ["non relational", "non-relational", "document store", "document database", "mongodb"],
    "documents": ["json documents", "bson documents", "bson", "json"],
    "collections": ["collection", "document collections"],
}

IGNORANCE_PATTERNS = [
    r"\bi\s+(do\s+not|don'?t)\s+know\b",
    r"\bi\s+have\s+no\s+(idea|clue)\b",
    r"\bno\s+idea\b",
    r"\bnot\s+sure\b",
    r"\bi\s+(do\s+not|don'?t)\s+remember\b",
    r"^\s*(skip|pass|idk|n/?a)\s*$",
    r"\bi\s+(cannot|can'?t)\s+recall\b",
]

NEGATION_PREFIXES = r"\b(?:not|never|no|isn'?t|aren'?t|is\s+not|are\s+not|does\s+not|doesn'?t|does\s+not\s+support|doesn'?t\s+support)\s+"

COMMON_VERBS = {
    "is", "are", "was", "were", "can", "cannot", "could", "has", "have", "had",
    "does", "do", "did", "stores", "store", "contains", "contain", "creates", "create",
    "organizes", "organize", "allows", "allow", "tracks", "track", "manages", "manage",
    "combines", "combine", "prevents", "prevent", "produces", "produce", "defines", "define",
    "performs", "perform", "used", "uses", "use", "reapplies", "reapply", "resolves", "resolve",
    "filters", "filter", "occurs", "occur", "evaluates", "evaluate", "provides", "provide",
    "runs", "run", "handles", "handle", "executes", "execute", "processes", "process",
    "operates", "operate", "works", "work", "blocks", "block", "passes", "pass",
}


def clean_verification_text(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\-]", " ", t)
    return t


def contains_keyword(text, keyword):
    text_clean = clean_verification_text(text)
    kw_clean = clean_verification_text(keyword).strip()
    if not text_clean or not kw_clean:
        return False

    candidates = [kw_clean]
    for alias in KEYWORD_ALIASES.get((keyword or "").lower(), []):
        candidates.append(clean_verification_text(alias).strip())

    for cand in candidates:
        if not cand:
            continue

        pattern = r"(?<!\w)" + re.escape(cand) + r"(?!\w)"
        for match in re.finditer(pattern, text_clean):
            start_pos = match.start()
            prefix = text_clean[:start_pos]
            # If candidate itself starts with intentional negative phrasing (e.g. "cannot be changed", "no labels"), accept it
            if cand.startswith(("cannot", "no ", "without")):
                return True
            # Check if this occurrence is directly preceded by a negation word
            if re.search(NEGATION_PREFIXES + r"$", prefix):
                continue
            return True

        # Symmetrical singular / plural word checks for single words
        if " " not in cand:
            variants = []
            if cand.endswith("ies") and len(cand) > 3:
                variants.append(cand[:-3] + "y")
            elif cand.endswith("es") and len(cand) > 3:
                variants.append(cand[:-2])
            elif cand.endswith("s") and len(cand) > 2:
                variants.append(cand[:-1])
            elif cand.endswith("y") and len(cand) > 1:
                variants.append(cand[:-1] + "ies")
            elif cand.endswith(("x", "z", "ch", "sh")):
                variants.append(cand + "es")
            else:
                variants.append(cand + "s")

            for v in variants:
                if v:
                    v_pattern = r"(?<!\w)" + re.escape(v) + r"(?!\w)"
                    for match in re.finditer(v_pattern, text_clean):
                        start_pos = match.start()
                        prefix = text_clean[:start_pos]
                        if re.search(NEGATION_PREFIXES + r"$", prefix):
                            continue
                        return True

    return False


def is_keyword_stuffing(answer: str, matched_keywords: list[str]) -> bool:
    if len(matched_keywords) < 2:
        return False
    tokens = re.findall(r"\b[a-zA-Z0-9_]+\b", answer.lower())
    if not tokens:
        return False

    # Extract target keyword tokens directly (excluding common grammatical prepositions/conjunctions)
    STOPWORDS = {"by", "in", "of", "to", "for", "with", "and", "or", "the", "a", "an", "as", "at", "on"}
    target_kw_words = set()
    for kw in matched_keywords:
        for w in re.findall(r"\b[a-zA-Z0-9_]+\b", clean_verification_text(kw)):
            if w not in STOPWORDS:
                target_kw_words.add(w)

    non_kw_tokens = [t for t in tokens if t not in target_kw_words]
    # 1. Answer has virtually no other words (at most 1)
    if len(non_kw_tokens) <= 1:
        return True

    # 2. Check if answer contains any finite verb / action predicate
    has_verb = any(t in COMMON_VERBS for t in non_kw_tokens)
    connector_tokens = [
        t for t in non_kw_tokens
        if t in {"and", "or", "the", "a", "an", "of", "to", "in", "for", "with", "vs", "versus", "by", "on", "at", "as"}
    ]
    # If there are no verbs and non-keyword tokens are solely conjunctions/prepositions
    if not has_verb and len(connector_tokens) == len(non_kw_tokens):
        return True

    # 3. Detect contiguous clusters of 3+ target keywords without punctuation or intervening words
    consecutive = 0
    max_consecutive = 0
    for t in tokens:
        if t in target_kw_words:
            consecutive += 1
            if consecutive > max_consecutive:
                max_consecutive = consecutive
        else:
            consecutive = 0

    if max_consecutive >= 3:
        kw_ratio = len([t for t in tokens if t in target_kw_words]) / len(tokens) if tokens else 0
        if not has_verb or kw_ratio >= 0.70:
            return True

    return False


# ==================================================
# SKILL VERIFICATION API
# POST /api/verify-answer
#
# Supports:
# 1. JSON: {"question": "...", "answer": "...", "skill": "..."}
# 2. FormData: question, answer, optional skill
# ==================================================


class VerifyAnswerRequest(BaseModel):
    question: str
    answer: str
    skill: str = ""


# Convert internal keywords into user-friendly concept names.
CONCEPT_LABELS = {
    "list": "Python list",
    "tuple": "Python tuple",
    "mutable": "Mutability: list values can change",
    "immutable": "Immutability: tuple values cannot be changed",
    "function": "Python functions",
    "reusable": "Reusable code",
    "code": "Code organization",
    "task": "Performing a specific task",
    "class": "Java class",
    "object": "Object instance",
    "blueprint": "Class as a blueprint",
    "instance": "Object as an instance of a class",
    "let": "let declaration",
    "const": "const declaration",
    "var": "var declaration",
    "scope": "Variable scope",
    "reassignment": "Reassignment rules (const prevents reassignment)",
    "semantic": "Semantic HTML",
    "meaning": "Meaningful HTML elements",
    "structure": "Page structure",
    "accessibility": "Accessibility",
    "flexbox": "Flexbox",
    "grid": "CSS Grid",
    "one-dimensional": "One-dimensional layout",
    "two-dimensional": "Two-dimensional layout",
    "row": "Row layout",
    "column": "Column layout",
    "supervised": "Supervised learning",
    "unsupervised": "Unsupervised learning",
    "labeled": "Labeled data",
    "unlabeled": "Unlabeled data",
    "artificial intelligence": "Artificial Intelligence",
    "machine": "Machines",
    "human": "Human intelligence",
    "intelligence": "Intelligent behavior",
    "git": "Git",
    "version": "Version tracking",
    "control": "Version control",
    "github": "GitHub",
    "repository": "Repositories",
    "collaboration": "Code collaboration",
    "git commit": "Git commit",
    "staged changes": "Staged changes",
    "local repository": "Local repository",
    "snapshot": "State snapshot",
    "commit message": "Commit message",
    "project": "Project files",
    "files": "Tracked files",
    "history": "Version history",
    "commits": "Committed revisions",
    "shallow copy": "Shallow copy",
    "deep copy": "Deep copy",
    "references": "Shared references",
    "nested": "Nested objects",
    "independent": "Independent copy",
    "merge conflict": "Merge conflict",
    "branches": "Git branches",
    "resolve": "Conflict resolution",
    "changes": "Code changes",
    "commit": "Commit changes",
    "metaclass": "Python metaclass",
    "class creation": "Class creation rules",
    "type": "type metaclass",
    "create": "Creating classes",
    "customize": "Customizing class behavior",
    "variables": "Variables",
    "values": "Data values",
    "store": "Storing data",
    "data": "Data types",
    "assignment": "Variable assignment",
    "list comprehension": "List comprehension",
    "generator": "Generator",
    "lazy evaluation": "Lazy evaluation",
    "memory": "Memory allocation",
    "heap": "Private heap",
    "reference counting": "Reference counting",
    "garbage collection": "Garbage collector",
    "cyclic": "Cyclic reference detection",
    "git merge": "Git merge",
    "git rebase": "Git rebase",
    "merge commit": "Merge commit",
    "linear history": "Linear commit history",
    # SQL
    "where": "SQL WHERE clause",
    "having": "SQL HAVING clause",
    "group by": "GROUP BY aggregation",
    "aggregate": "Aggregate functions",
    # React
    "state": "React component state",
    "props": "React component props",
    "parent": "Parent component",
    # Docker
    "image": "Docker image blueprint",
    "container": "Docker container instance",
    "running": "Running runtime instance",
    # AWS
    "ec2": "AWS EC2 compute service",
    "s3": "AWS S3 object storage",
    "compute": "Cloud compute capacity",
    "storage": "Cloud object storage",
    # C++
    "stack": "Stack memory",
    "automatic": "Automatic stack allocation",
    "dynamic": "Dynamic heap allocation",
    # TypeScript
    "interface": "TypeScript interface",
    "declaration merging": "TypeScript declaration merging",
    "union": "TypeScript union types",
    # FastAPI & Pydantic
    "pydantic": "Pydantic data models",
    "type hints": "Python type hints",
    "validation": "Request data validation",
    "schema": "Data schema definition",
    # Django
    "orm": "Django ORM",
    "migrations": "Django database migrations",
    "models": "Django model classes",
    # Node.js
    "event loop": "Node.js event loop",
    "asynchronous": "Asynchronous non-blocking I/O",
    "single threaded": "Single-threaded model",
    "callbacks": "Callbacks and event handling",
    # MongoDB
    "nosql": "NoSQL document model",
    "documents": "Document storage format",
    "collections": "MongoDB collections",
}


def evaluate_single_answer(question: str, answer: str, skill: str = "") -> dict:
    q_clean = (question or "").strip()
    a_clean = (answer or "").strip()
    s_clean = (skill or "").strip() or QUESTION_TO_SKILL.get(q_clean, "")

    rule = VERIFICATION_RULES.get(q_clean)

    if rule is None:
        return {
            "question": q_clean,
            "skill": s_clean,
            "status": "Unable to Evaluate",
            "is_correct": False,
            "score": 0,
            "feedback": "No verification rule is available for this question.",
            "matched_concepts": [],
            "missing_concepts": [],
            "matched_keywords": [],
            "sample_answer": "",
        }

    keywords = rule["keywords"]
    required = rule["required"]
    anchors = rule.get("anchors", set())
    min_core = rule.get("min_core", 1)

    if not a_clean:
        return {
            "question": q_clean,
            "skill": s_clean,
            "status": "Incorrect",
            "is_correct": False,
            "score": 0.0,
            "feedback": "No answer provided.",
            "matched_concepts": [],
            "missing_concepts": [CONCEPT_LABELS.get(k, k) for k in keywords],
            "matched_keywords": [],
            "sample_answer": rule.get("sample_answer", ""),
        }

    # Issue 6: Admission-of-ignorance detection
    a_lower = a_clean.lower()
    is_ignorant = any(re.search(pat, a_lower) for pat in IGNORANCE_PATTERNS)

    matched_keywords = [
        keyword for keyword in keywords if contains_keyword(a_clean, keyword)
    ]

    missing_keywords = [
        keyword for keyword in keywords if keyword not in matched_keywords
    ]

    # Raw coverage score: proportion of total keywords matched
    score = (
        round(len(matched_keywords) / len(keywords) * 100, 2)
        if keywords else 0.0
    )

    matched_concepts = [
        CONCEPT_LABELS.get(keyword, keyword) for keyword in matched_keywords
    ]

    missing_concepts = [
        CONCEPT_LABELS.get(keyword, keyword) for keyword in missing_keywords
    ]

    core_concepts_matched = [k for k in matched_keywords if k not in anchors]

    # Issue 6: Handle admissions of ignorance
    if is_ignorant:
        has_anchor = (not anchors) or any(k in matched_keywords for k in anchors)
        has_valid_explanation = (
            has_anchor
            and len(matched_keywords) >= required
            and len(core_concepts_matched) >= min_core
            and not is_keyword_stuffing(a_clean, matched_keywords)
            and len(re.findall(r"\b[a-zA-Z0-9_]+\b", a_clean)) > 7
        )
        if not has_valid_explanation:
            return {
                "question": q_clean,
                "skill": s_clean,
                "status": "Incorrect",
                "is_correct": False,
                "score": 0.0,
                "feedback": "Knowledge was disclaimed or no valid technical explanation was provided.",
                "matched_concepts": [],
                "missing_concepts": [CONCEPT_LABELS.get(k, k) for k in keywords],
                "matched_keywords": [],
                "sample_answer": rule.get("sample_answer", ""),
            }

    # Issue 5: Generic anchor words only in irrelevant answers
    if matched_keywords and not core_concepts_matched and anchors:
        return {
            "question": q_clean,
            "skill": s_clean,
            "status": "Incorrect",
            "is_correct": False,
            "score": 0.0,
            "feedback": "Your answer mentions the question topic but does not explain the required concepts.",
            "matched_concepts": matched_concepts,
            "missing_concepts": missing_concepts,
            "matched_keywords": matched_keywords,
            "sample_answer": rule.get("sample_answer", ""),
        }

    # Issue 1: Keyword stuffing safeguard
    if is_keyword_stuffing(a_clean, matched_keywords):
        return {
            "question": q_clean,
            "skill": s_clean,
            "status": "Partially Correct",
            "is_correct": False,
            "score": min(score, 30.0),
            "feedback": "Your answer appears to be a list of keywords without explanatory context. Please explain how these concepts relate.",
            "matched_concepts": matched_concepts,
            "missing_concepts": missing_concepts,
            "matched_keywords": matched_keywords,
            "sample_answer": rule.get("sample_answer", ""),
        }

    # Issue 2: Harmonize required keyword count and status logic
    # An answer is Correct when both the required keyword count is satisfied
    # and the requisite number of core technical concepts (min_core) are present.
    if len(matched_keywords) >= required and len(core_concepts_matched) >= min_core:
        status = "Correct"
        feedback = "Good answer. The required concepts are covered."
    elif len(matched_keywords) > 0:
        status = "Partially Correct"
        feedback = (
            "Your answer contains some correct concepts. "
            "Add more explanation about the missing concepts."
        )
    else:
        status = "Incorrect"
        feedback = (
            "The expected concepts were not found. "
            "Review the question and try again."
        )

    return {
        "question": q_clean,
        "skill": s_clean,
        "status": status,
        "is_correct": status == "Correct",
        "score": score,
        "feedback": feedback,
        "matched_concepts": matched_concepts,
        "missing_concepts": missing_concepts,
        "matched_keywords": matched_keywords,
        "sample_answer": rule.get("sample_answer", ""),
    }


@app.post("/api/verify-answer")
def verify_answer(
    request: VerifyAnswerRequest,
    current_user: models.User = Depends(require_role("student")),
):
    return evaluate_single_answer(request.question, request.answer, request.skill)


# ==================================================
# STUDENT ANALYSIS HISTORY
# ==================================================

class VerificationAnswerItem(BaseModel):
    question: str
    answer: str


class VerificationSubmissionRequest(BaseModel):
    answers: list[VerificationAnswerItem]


@app.put("/api/history/{history_id}/verification")
def update_analysis_verification(
    history_id: int,
    submission: VerificationSubmissionRequest,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    record = (
        db.query(models.AnalysisHistory)
        .filter(
            models.AnalysisHistory.id == history_id,
            models.AnalysisHistory.user_id == current_user.id,
        )
        .first()
    )

    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis history record not found.",
        )

    if record.final_score is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Skill verification has already been completed and finalized for this analysis session.",
        )

    report_data = json.loads(record.report_data or "{}")
    expected_questions = report_data.get("expected_questions", [])

    # Case 1: No verification questions were required/available for this session
    if not expected_questions:
        server_final_score = record.overall_score

        stmt = (
            update(models.AnalysisHistory)
            .where(
                models.AnalysisHistory.id == history_id,
                models.AnalysisHistory.user_id == current_user.id,
                models.AnalysisHistory.final_score.is_(None),
            )
            .values(
                verification_score=None,
                final_score=server_final_score,
            )
        )
        result = db.execute(stmt)
        db.commit()

        if result.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Skill verification has already been completed and finalized for this analysis session.",
            )

        return {
            "message": "No verification questions required for this analysis session.",
            "history_id": record.id,
            "verification_status": "not_available",
            "verification_score": None,
            "final_score": server_final_score,
            "results": {},
        }

    # Case 2: Verification questions are required - enforce completeness & authenticity
    submitted_items = submission.answers
    submitted_questions = [a.question.strip() for a in submitted_items]

    # Reject duplicate questions
    if len(submitted_questions) != len(set(submitted_questions)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Duplicate questions detected in submission.",
        )

    # Reject unknown/unauthorized questions or incomplete sets
    if set(submitted_questions) != set(expected_questions):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Incomplete or invalid submission. Expected all {len(expected_questions)} "
                f"assigned questions for this session."
            ),
        )

    # Server-Side evaluation
    answers_map = {a.question.strip(): a.answer.strip() for a in submitted_items}
    evaluated_results = {}
    total_score = 0.0

    for q_text in expected_questions:
        ans_text = answers_map.get(q_text, "")
        eval_res = evaluate_single_answer(q_text, ans_text)
        q_score = float(eval_res["score"])
        total_score += q_score
        evaluated_results[q_text] = eval_res

    server_verification_score = round(total_score / len(expected_questions), 2)
    server_final_score = round(
        (record.match_score * 0.40) +
        (record.similarity_score * 0.20) +
        (server_verification_score * 0.40),
        2,
    )

    report_data["verification_results"] = evaluated_results
    updated_report_json = json.dumps(report_data)

    # Atomic conditional update guarded by final_score IS NULL
    stmt = (
        update(models.AnalysisHistory)
        .where(
            models.AnalysisHistory.id == history_id,
            models.AnalysisHistory.user_id == current_user.id,
            models.AnalysisHistory.final_score.is_(None),
        )
        .values(
            verification_score=server_verification_score,
            final_score=server_final_score,
            report_data=updated_report_json,
        )
    )
    result = db.execute(stmt)
    db.commit()

    if result.rowcount == 0:
        existing = db.get(models.AnalysisHistory, history_id)
        if not existing or existing.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Analysis history record not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Skill verification has already been completed and finalized for this analysis session.",
        )

    return {
        "message": "Verification completed and final score calculated successfully.",
        "history_id": record.id,
        "verification_status": "completed",
        "verification_score": server_verification_score,
        "final_score": server_final_score,
        "results": evaluated_results,
    }

@app.get("/api/history")
def get_analysis_history(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    records = (
        db.query(models.AnalysisHistory)
        .options(defer(models.AnalysisHistory.report_data))
        .filter(models.AnalysisHistory.user_id == current_user.id)
        .order_by(models.AnalysisHistory.created_at.desc())
        .all()
    )

    return [
        {
            "id": record.id,
            "resume_filename": record.resume_filename,
            "job_title": record.job_title,
            "match_score": record.match_score,
            "similarity_score": record.similarity_score,
            "overall_score": record.overall_score,
            "ml_predicted_score": record.ml_predicted_score,
            "verification_score": record.verification_score,
            "final_score": record.final_score,
            "created_at": record.created_at,
        }
        for record in records
    ]


@app.get("/api/history/{history_id}")
def get_analysis_history_detail(
    history_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    record = (
        db.query(models.AnalysisHistory)
        .filter(
            models.AnalysisHistory.id == history_id,
            models.AnalysisHistory.user_id == current_user.id,
        )
        .first()
    )

    if not record:
        raise HTTPException(
            status_code=404,
            detail="Analysis history record not found.",
        )

    return {
        "id": record.id,
        "resume_filename": record.resume_filename,
        "job_title": record.job_title,
        "match_score": record.match_score,
        "similarity_score": record.similarity_score,
        "overall_score": record.overall_score,
        "ml_predicted_score": record.ml_predicted_score,
        "verification_score": record.verification_score,
        "final_score": record.final_score,
        "report_data": json.loads(record.report_data),
        "created_at": record.created_at,
    }


@app.delete("/api/history/{history_id}")
def delete_analysis_history(
    history_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role("student")),
):
    record = (
        db.query(models.AnalysisHistory)
        .filter(
            models.AnalysisHistory.id == history_id,
            models.AnalysisHistory.user_id == current_user.id,
        )
        .first()
    )

    if not record:
        raise HTTPException(
            status_code=404,
            detail="Analysis history record not found.",
        )

    if record.application_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete an analysis history record associated with an active job application.",
        )

    db.delete(record)
    db.commit()

    return {"message": "Analysis history deleted successfully."}
