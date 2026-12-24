"""Per-address request limits for endpoints that anyone can call without signing in."""
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..auth.admin_security import get_client_ip
from ..database.connection import get_db
from .security_rate_limiter import check_rate_limit


def limit_by_ip(name: str, limit: int, window_seconds: int = 60):
    """Route dependency: at most ``limit`` calls per address in each window, then 429."""
    def dependency(request: Request, db: Session = Depends(get_db)) -> None:
        ip = get_client_ip(request) or "unknown"
        check_rate_limit(db, bucket_key=f"public_{name}:{ip}", limit=limit, window_seconds=window_seconds,
                         ip_address=ip, endpoint=name)
    return Depends(dependency)
