
import getpass

from database import Base, engine, SessionLocal
from models import User, CompanyProfile
from security import password_hash


def create_admin():
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()

    try:
        email = input("Admin email: ").strip().lower()
        company_name = input("Company name: ").strip()

        if not email or not company_name:
            print("Email and company name are required.")
            return

        existing_user = db.query(User).filter(User.email == email).first()

        if existing_user:
            print("This email already exists. No changes made.")
            return

        password = getpass.getpass("Create admin password: ")
        confirm_password = getpass.getpass("Confirm admin password: ")

        if len(password) < 8 or len(password) > 128:
            print("Password must be 8 to 128 characters.")
            return

        if password != confirm_password:
            print("Passwords do not match.")
            return

        admin = User(
            email=email,
            password_hash=password_hash.hash(password),
            role="company",
        )

        db.add(admin)
        db.flush()

        profile = CompanyProfile(
            user_id=admin.id,
            company_name=company_name,
            verification_status="approved",
        )

        db.add(profile)
        db.commit()

        print("Admin account created successfully!")
        print("Email:", email)

    except Exception as error:
        db.rollback()
        print("Admin creation failed:", error)

    finally:
        db.close()


if __name__ == "__main__":
    create_admin()
