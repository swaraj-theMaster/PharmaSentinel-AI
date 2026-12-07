"""Authentication and the authenticated actor.

1. The client sends ``Authorization: Bearer <Firebase ID token>``.
2. The token is verified by the Firebase Admin SDK (``check_revoked=True`` so
   disabled logins are refused). In Stage 3 the token comes from the **Auth
   emulator**; ``config.load_settings`` refuses any non-development mode, so an
   emulator token can never be accepted by a production deployment.
3. The actor (role, organisation, driver) is loaded from the server-side
   ``users/{uid}`` profile – never from the request body or token claims.
4. Pending / suspended accounts and logins without a profile get no
   operational privileges.
"""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header
from firebase_admin import auth as fb_auth

from .errors import ApiError
from .firebase import auth_client, db, settings
from .operations import Actor


def _bearer(authorization: Optional[str]) -> str:
    if not authorization:
        raise ApiError("unauthenticated", "Sign in first: this request has no Authorization header.")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError("unauthenticated", "Use 'Authorization: Bearer <Firebase ID token>'.")
    return token.strip()


def verify_token(authorization: Optional[str] = Header(default=None)) -> dict:
    token = _bearer(authorization)
    auth = auth_client()
    s = settings()
    try:
        claims = auth.verify_id_token(token, check_revoked=True)
    except fb_auth.ExpiredIdTokenError:
        raise ApiError("token_expired", "Your sign-in has expired. Please sign in again.")
    except fb_auth.RevokedIdTokenError:
        raise ApiError("token_expired", "Your session was revoked. Please sign in again.")
    except fb_auth.UserDisabledError:
        raise ApiError("account_suspended", "This login is disabled.")
    except (fb_auth.InvalidIdTokenError, ValueError):
        raise ApiError("invalid_token", "The sign-in token is not valid. Please sign in again.")
    except Exception:  # emulator or Firebase Auth unreachable (no internal details in the response)
        raise ApiError("service_unavailable", "Could not verify the sign-in token right now. Please try again.")
    if s.is_production:
        expected_iss = f"https://securetoken.google.com/{s.project_id}"
        if claims.get("aud") != s.project_id or claims.get("iss") != expected_iss:
            raise ApiError("invalid_token", "The sign-in token does not belong to this Firebase project.")
        provider = (claims.get("firebase") or {}).get("sign_in_provider")
        if not provider or provider == "anonymous":
            raise ApiError("invalid_token", "Anonymous sign-in is not allowed in production.")
    from .security import limiter

    limiter.hit_user(claims["uid"])   # Stage 13: per-authenticated-user rate limit (after verification only)
    return {
        "uid": claims["uid"],
        "email": claims.get("email"),
        "email_verified": bool(claims.get("email_verified", False)),
    }


def load_profile(uid: str) -> dict | None:
    snap = db().collection("users").document(uid).get()
    return snap.to_dict() if snap.exists else None


def actor_from_profile(p: dict) -> Actor:
    return Actor(
        uid=p["uid"], role=p["role"], status=p["status"], displayName=p.get("displayName", ""),
        email=p.get("email", ""), organizationId=p.get("organizationId"), driverId=p.get("driverId"),
        isDemoAccount=bool(p.get("isDemoAccount")),
    )


def current_profile(identity: dict = Depends(verify_token)) -> dict:
    """The profile of the signed-in user, whatever its status (for /me)."""
    if settings().require_email_verified and not identity.get("email_verified"):
        # Stage 13: refused BEFORE any Firestore read, so unverified logins cost no database quota.
        raise ApiError("email_unverified", "Verify your email address first (check your inbox), then sign in again.")
    profile = load_profile(identity["uid"])
    if profile is None:
        raise ApiError("profile_missing",
                       "This login has no PharmaSentinel profile yet. Finish registration first; until then it has "
                       "no access to any data.")
    return {**profile, "_email_verified": bool(identity.get("email_verified", False))}


def verified_identity(identity: dict = Depends(verify_token)) -> dict:
    """Ensures email is verified when REQUIRE_EMAIL_VERIFIED is enabled (production)."""
    if settings().require_email_verified and not identity.get("email_verified"):
        raise ApiError("email_unverified", "Verify your email address first before continuing.")
    return identity


def active_actor(profile: dict = Depends(current_profile)) -> Actor:
    """Every operational and data endpoint requires an *active* account."""
    if settings().require_email_verified and not profile.get("_email_verified"):
        raise ApiError("email_unverified", "Verify your email address first before using the portal.")
    status = profile.get("status")
    if status == "pending":
        raise ApiError("account_pending", "Your account is waiting for review. You can use the portal once it is approved.")
    if status == "suspended":
        raise ApiError("account_suspended", "This account is suspended.")
    if status != "active":
        raise ApiError("forbidden", "This account is not active.")
    role = profile.get("role")
    if role in ("manufacturer", "warehouse", "distributor", "pharmacy") and not profile.get("organizationId"):
        raise ApiError("forbidden", "This account is not linked to an organisation yet.")
    if role == "driver" and not profile.get("driverId"):
        raise ApiError("forbidden", "This account is not linked to a driver record yet.")
    return actor_from_profile(profile)
