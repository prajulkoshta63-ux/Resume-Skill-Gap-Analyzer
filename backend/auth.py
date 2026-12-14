
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
import secrets
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
from sqlalchemy.exc import IntegrityError
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from database import get_db
from models import User, CompanyProfile
from rate_limiter import enforce_rate_limit, RATE_LIMIT_LOGIN, RATE_LIMIT_REGISTER
from security import (
    password_hash,
    JWT_SECRET_KEY,
    JWT_ALGORITHM,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    GOOGLE_CLIENT_ID,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
bearer_scheme = HTTPBearer(auto_error=False)


class StudentRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class CompanyRegisterRequest(BaseModel):
    company_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=1, max_length=128)
    contact_person: str = Field(min_length=2, max_length=200)
    phone_number: str | None = Field(default=None, max_length=50)
    website: str | None = Field(default=None, max_length=500)

    @field_validator("company_name", "contact_person")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Must contain at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("phone_number", "website")
    @classmethod
    def normalize_optional_fields(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if info.field_name == "website" and not cleaned.lower().startswith(("http://", "https://")):
            raise ValueError("Website URL must start with http:// or https://.")
        return cleaned

    @model_validator(mode="after")
    def validate_passwords_match(self):
        if self.password != self.confirm_password:
            raise ValueError("Password and confirm password do not match.")
        return self


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    role: Literal["student", "admin", "company", "superadmin"]


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=1)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(user.id),
        "role": user.role,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }

    return jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:

    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Valid authentication is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
        )

        user_id = int(payload.get("sub", ""))

    except (jwt.InvalidTokenError, TypeError, ValueError):
        raise unauthorized

    user = db.get(User, user_id)

    if user is None or not user.is_active:
        raise unauthorized

    if payload.get("role") != user.role:
        raise unauthorized

    return user


def require_role(*allowed_roles: str):
    def role_dependency(
        current_user: User = Depends(get_current_user),
    ) -> User:

        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource.",
            )

        return current_user

    return role_dependency


# ==================================================
# STUDENT REGISTRATION
# ==================================================

@router.post("/student/register", status_code=status.HTTP_201_CREATED)
def register_student(
    request: Request,
    data: StudentRegisterRequest,
    db: Session = Depends(get_db),
):
    enforce_rate_limit(request, "registration", *RATE_LIMIT_REGISTER)

    email = str(data.email).lower()

    existing_user = db.query(User).filter(
        User.email == email
    ).first()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email,
        password_hash=password_hash.hash(data.password),
        role="student",
    )

    try:
        db.add(user)
        db.commit()
        db.refresh(user)

    except Exception:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create the student account.",
        )

    return {
        "message": "Student account created successfully.",
        "user_id": user.id,
        "email": user.email,
        "role": user.role,
    }


# ==================================================
# COMPANY / RECRUITER REGISTRATION
# ==================================================

@router.post("/company/register", status_code=status.HTTP_201_CREATED)
def register_company(
    request: Request,
    data: CompanyRegisterRequest,
    db: Session = Depends(get_db),
):
    enforce_rate_limit(request, "registration", *RATE_LIMIT_REGISTER)

    email = str(data.email).strip().lower()

    existing_user = db.query(User).filter(
        User.email == email
    ).first()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email,
        password_hash=password_hash.hash(data.password),
        role="company",
    )

    try:
        db.add(user)
        db.flush()

        company_profile = CompanyProfile(
            user_id=user.id,
            company_name=data.company_name,
            contact_person=data.contact_person,
            phone_number=data.phone_number,
            website=data.website,
            verification_status="pending",
        )
        db.add(company_profile)
        db.commit()
        db.refresh(user)
        db.refresh(company_profile)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create the company account.",
        )

    return {
        "message": (
            "Company account registered and pending administrative verification. "
            "Recruiter dashboard access will be enabled once your account is approved."
        ),
        "user_id": user.id,
        "email": user.email,
        "role": user.role,
        "company_name": company_profile.company_name,
        "verification_status": company_profile.verification_status,
    }


# ==================================================
# LOGIN - STUDENT AND ADMIN
# ==================================================

@router.post("/login")
def login(
    request: Request,
    data: LoginRequest,
    db: Session = Depends(get_db),
):
    enforce_rate_limit(request, "login", *RATE_LIMIT_LOGIN)

    email = str(data.email).lower()

    user = db.query(User).filter(
        User.email == email
    ).first()

    if (
        user is None
        or not user.is_active
        or not password_hash.verify(
            data.password,
            user.password_hash,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if data.role == "superadmin":
        expected_role = "superadmin"
    elif data.role == "student":
        expected_role = "student"
    else:
        # Preserve legacy "admin" -> "company" login mapping strictly for company accounts, never superadmin
        expected_role = "company"

    if user.role != expected_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You selected the wrong account type.",
        )

    if user.role == "company":
        company_profile = (
            db.query(CompanyProfile)
            .filter(CompanyProfile.user_id == user.id)
            .first()
        )
        if company_profile is not None:
            v_status = (company_profile.verification_status or "").strip().lower()
            if v_status != "approved":
                if v_status == "rejected":
                    reason_text = (company_profile.rejection_reason or "").strip()
                    reason_suffix = f" Reason: {reason_text}" if reason_text else ""
                    detail = (
                        "Your company registration was rejected and cannot access the recruiter dashboard."
                        f"{reason_suffix}"
                    )
                else:
                    detail = (
                        "Your company account is pending administrative verification. "
                        "Recruiter dashboard access will be enabled once your account is approved."
                    )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=detail,
                )

    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "role": user.role,
        "user_id": user.id,
    }


# ==================================================
# CURRENT USER
# ==================================================



@router.post("/google")
def google_login(
    request: Request,
    data: GoogleLoginRequest,
    db: Session = Depends(get_db),
):
    enforce_rate_limit(request, "google login", *RATE_LIMIT_LOGIN)

    if not GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=500,
            detail="Google authentication is not configured on the server.",
        )

    try:
        google_user = id_token.verify_oauth2_token(
            data.credential,
            google_requests.Request(),
            GOOGLE_CLIENT_ID,
        )
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Invalid Google credential.",
        )

    email = google_user.get("email", "").strip().lower()

    if not email or google_user.get("email_verified") is not True:
        raise HTTPException(
            status_code=401,
            detail="Google email is not verified.",
        )

    user = db.query(User).filter(User.email == email).first()

    if user is not None:
        if not user.is_active:
            raise HTTPException(
                status_code=403,
                detail="This account is inactive.",
            )

        if user.role != "student":
            raise HTTPException(
                status_code=403,
                detail="Google Sign-In is available only for student accounts.",
            )
    else:
        user = User(
            email=email,
            password_hash=password_hash.hash(secrets.token_urlsafe(32)),
            role="student",
        )

        try:
            db.add(user)
            db.commit()
            db.refresh(user)
        except IntegrityError:
            db.rollback()
            user = db.query(User).filter(User.email == email).first()

            if user is None or not user.is_active or user.role != "student":
                raise HTTPException(
                    status_code=409,
                    detail="Could not create or access this student account.",
                )

    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
        "role": user.role,
        "user_id": user.id,
    }

@router.get("/me")
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    payload = {
        "id": current_user.id,
        "email": current_user.email,
        "role": current_user.role,
        "is_active": current_user.is_active,
    }

    if current_user.role == "company":
        company_profile = (
            db.query(CompanyProfile)
            .filter(CompanyProfile.user_id == current_user.id)
            .first()
        )
        if company_profile is not None:
            payload["verification_status"] = company_profile.verification_status
            payload["company_name"] = company_profile.company_name

    return payload
