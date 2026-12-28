import argparse
import sys

from sqlalchemy import select

from .database import SessionLocal
from .models import User


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage CommercePilot administrator roles.")
    parser.add_argument("email", help="Email address of an existing CommercePilot account")
    parser.add_argument("role", choices=("admin", "seller"), help="Role to assign")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == args.email.strip().lower()))
        if not user:
            print("User not found. Create the account before assigning a role.", file=sys.stderr)
            return 1
        user.role = args.role
        db.commit()
        print(f"Assigned role '{args.role}' to account {user.id}.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
