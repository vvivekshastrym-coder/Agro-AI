"""Server-authoritative App-Only Premium Access & Feature Flag Service."""
from __future__ import annotations

from typing import Any, Dict, Optional
from sqlalchemy.orm import Session

from ..database.models import AppFeatureConfig
from .security_rate_limiter import ensure_phase_a_schema


def evaluate_feature_access(
    db: Session,
    *,
    feature_key: str,
    client_platform: str = "web",  # 'web' | 'android' | 'ios'
) -> Dict[str, Any]:
    """
    Decides on the server whether a feature is enabled, in preview_app_required mode, or disabled.
    Play Store URL is ONLY returned when play_listing_verified=True AND play_store_url & android_package_id are set.
    """
    ensure_phase_a_schema(db)
    cfg = db.query(AppFeatureConfig).filter(AppFeatureConfig.feature_key == feature_key).first()
    if not cfg:
        return {
            "feature_key": feature_key,
            "allowed": False,
            "mode": "disabled",
            "reason": "Feature is not configured.",
            "coming_soon": True,
            "play_store_url": None,
            "android_package_id": None,
        }

    if not cfg.enabled_globally:
        if client_platform.lower() not in ("android", "ios", "capacitor") and cfg.web_mode == "preview_app_required":
            # Closed everywhere, but the website still shows only the "Get the app" card.
            return {
                "feature_key": feature_key,
                "allowed": False,
                "mode": "preview_app_required",
                "reason": "This feature is available in the Agro AI Android app.",
                "coming_soon": True,
                "play_store_url": None,
                "android_package_id": None,
            }
        return {
            "feature_key": feature_key,
            "allowed": False,
            "mode": "disabled",
            "reason": "This feature is currently disabled by Super Admin.",
            "coming_soon": not cfg.play_listing_verified,
            "play_store_url": None,
            "android_package_id": None,
        }

    is_mobile = client_platform.lower() in ("android", "ios", "capacitor")
    if is_mobile:
        allowed = cfg.app_mode == "full"
        return {
            "feature_key": feature_key,
            "allowed": allowed,
            "mode": cfg.app_mode,
            "reason": None if allowed else "Disabled in mobile app.",
            "coming_soon": False,
            "play_store_url": None,
            "android_package_id": cfg.android_package_id,
        }

    # Web platform
    verified_url = (
        cfg.play_store_url.strip()
        if cfg.play_listing_verified and cfg.play_store_url.strip() and cfg.android_package_id.strip()
        else None
    )
    if cfg.web_mode == "off":
        return {
            "feature_key": feature_key,
            "allowed": False,
            "mode": "off",
            "reason": "This feature is not available on the website.",
            "coming_soon": False,
            "play_store_url": None,
            "android_package_id": None,
        }
    if cfg.web_mode == "preview_app_required":
        return {
            "feature_key": feature_key,
            "allowed": False,
            "mode": "preview_app_required",
            "reason": "This feature is available in the Agro AI Android app.",
            "coming_soon": verified_url is None,
            "play_store_url": verified_url,
            "android_package_id": cfg.android_package_id if verified_url else None,
        }

    return {
        "feature_key": feature_key,
        "allowed": True,
        "mode": "full",
        "reason": None,
        "coming_soon": verified_url is None,
        "play_store_url": verified_url,
        "android_package_id": cfg.android_package_id if verified_url else None,
    }
