"""Create the launch plans as DRAFTS (File 22). Nothing is published until the Super Admin publishes.

Run:  python -m backend.scripts.seed_subscription_plans_draft   (DATABASE_URL set). The admin panel has the same button.
"""
from app.database.connection import SessionLocal
from app.services.launch_plans import create_launch_plan_drafts


def main() -> None:
    with SessionLocal() as db:
        print(create_launch_plan_drafts(db))


if __name__ == "__main__":
    main()
