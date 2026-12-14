import getpass

from database import SessionLocal
from models import User
from security import password_hash


def main():
    db = SessionLocal()

    try:
        email = input("Admin email: ").strip().lower()

        admin = db.query(User).filter(
            User.email == email,
            User.role == "company"
        ).first()

        if not admin:
            print("Admin account not found.")
        else:
            password = getpass.getpass("Enter new password: ")
            confirm = getpass.getpass("Confirm new password: ")

            if len(password) < 8 or len(password) > 128:
                print("Password must be 8 to 128 characters.")
            elif password != confirm:
                print("Passwords do not match.")
            else:
                admin.password_hash = password_hash.hash(password)
                db.commit()
                print("Admin password reset successfully!")

    except Exception as error:
        db.rollback()
        print("Error:", error)

    finally:
        db.close()


if __name__ == "__main__":
    main()
