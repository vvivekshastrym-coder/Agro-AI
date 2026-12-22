"""Create the launch plans as DRAFTS (File 22). Nothing is published or offered until the Super Admin publishes.

Run:  python -m backend.scripts.seed_subscription_plans_draft          (from the repo root, DATABASE_URL set)
Safe to run twice: a plan whose slug exists is left alone. Prices and limits are plain data here, edited later
in the admin panel; they are not read by the application from this file. Kannada text is a DRAFT for review.
"""
import uuid

from app.database.connection import SessionLocal
from app.database.models import PlanEntitlement, SubscriptionPlan, SubscriptionPlanVersion

PLANS = [
    dict(slug="basic", name="Basic", name_kn="ಬೇಸಿಕ್", price=2900, diag=10, chat=100, sort=10, hidden=False,
         desc="10 AI leaf diagnoses and 100 AgroGPT questions every month.",
         desc_kn="ಪ್ರತಿ ತಿಂಗಳು 10 AI ಎಲೆ ರೋಗ ಪತ್ತೆ ಮತ್ತು 100 AgroGPT ಪ್ರಶ್ನೆಗಳು."),
    dict(slug="pro", name="Pro", name_kn="ಪ್ರೊ", price=9900, diag=50, chat=500, sort=20, hidden=False,
         desc="50 AI leaf diagnoses and 500 AgroGPT questions every month.",
         desc_kn="ಪ್ರತಿ ತಿಂಗಳು 50 AI ಎಲೆ ರೋಗ ಪತ್ತೆ ಮತ್ತು 500 AgroGPT ಪ್ರಶ್ನೆಗಳು."),
    dict(slug="premium", name="Premium", name_kn="ಪ್ರೀಮಿಯಂ", price=19900, diag=100, chat=1500, sort=30, hidden=True,
         desc="100 AI leaf diagnoses and 1500 AgroGPT questions every month.",
         desc_kn="ಪ್ರತಿ ತಿಂಗಳು 100 AI ಎಲೆ ರೋಗ ಪತ್ತೆ ಮತ್ತು 1500 AgroGPT ಪ್ರಶ್ನೆಗಳು."),
]


def main() -> None:
    with SessionLocal() as db:
        for p in PLANS:
            if db.query(SubscriptionPlan).filter_by(slug=p["slug"]).first():
                print(f"skip {p['slug']}: already exists")
                continue
            plan = SubscriptionPlan(id=str(uuid.uuid4()), slug=p["slug"], status="draft")
            db.add(plan)
            db.flush()
            v = SubscriptionPlanVersion(
                id=str(uuid.uuid4()), plan_id=plan.id, version=1, name=p["name"], name_kn=p["name_kn"],
                description=p["desc"], description_kn=p["desc_kn"], price_minor=p["price"], currency="INR",
                billing_interval="monthly", benefits=[p["desc"]], is_published=False, hidden=p["hidden"], sort_order=p["sort"])
            db.add(v)
            db.flush()
            for key, limit in (("diagnose_leaf", p["diag"]), ("kisan_chat", p["chat"])):
                db.add(PlanEntitlement(id=str(uuid.uuid4()), plan_version_id=v.id, feature_key=key, enabled=True,
                                       usage_limit=limit, limit_period="monthly"))
            print(f"created draft {p['slug']}")
        db.commit()


if __name__ == "__main__":
    main()
