import getpass
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from database import Base, engine, SessionLocal
from models import User
from security import password_hash

_email_adapter = TypeAdapter(EmailStr)


def create_superadmin_account(
    db: Session,
    email: str,
    password: str,
    confirm_password: str,
) -> tuple[bool, str]:
    """
    Safely creates a single platform superadmin account inside the provided DB session.
    Returns (success, message) without exposing password hashes or secrets.
    """
    existing_superadmin = db.query(User).filter(User.role == "superadmin").first()
    if existing_superadmin is not None:
        return False, "A platform superadmin account already exists. No changes made."

    normalized_email = (email or "").strip().lower()
    if not normalized_email:
        return False, "Email is required."

    try:
        normalized_email = str(_email_adapter.validate_python(normalized_email)).strip().lower()
    except ValidationError:
        return False, "Invalid email address format."

    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user is not None:
        return False, "An account with this email already exists. No changes made."

    if len(password or "") < 8 or len(password or "") > 128:
        return False, "Password must be 8 to 128 characters."

    if password != confirm_password:
        return False, "Passwords do not match."

    try:
        superadmin = User(
            email=normalized_email,
            password_hash=password_hash.hash(password),
            role="superadmin",
            is_active=True,
        )
        db.add(superadmin)
        db.commit()
        db.refresh(superadmin)
        return True, f"Platform superadmin account created successfully for {superadmin.email}."
    except Exception as exc:
        db.rollback()
        return False, f"Superadmin creation failed: {type(exc).__name__}"


def main() -> int:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        existing_superadmin = db.query(User).filter(User.role == "superadmin").first()
        if existing_superadmin is not None:
            print("A platform superadmin account already exists. Exiting without creating another.")
            return 1

        email = input("Superadmin email: ").strip()
        password = getpass.getpass("Create superadmin password (min 8 chars): ")
        confirm_password = getpass.getpass("Confirm superadmin password: ")

        ok, message = create_superadmin_account(db, email, password, confirm_password)
        print(message)
        return 0 if ok else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
