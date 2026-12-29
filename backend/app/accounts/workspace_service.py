from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable

from ..auth.service import user_view_from_row
from ..auth.tokens import PostgresTokenVerifier, VerifiedSessionIdentity
from ..db.database import Database, decode_string_list, encode_string_list, format_timestamp, parse_timestamp
from ..downloads.access import APP_ROLES, SIRAP_ACCESS_REGION_IDS, read_app_role
from ..downloads.errors import BrokerError

MAX_SAVED_SOLUTION_SCENARIOS = 20


def current_sirap_ids(values: list[str] | tuple[str, ...]) -> list[str]:
    seen: list[str] = []
    for val in values:
        if val in SIRAP_ACCESS_REGION_IDS and val not in seen:
            seen.append(val)
    return seen


def role_to_tier(role: str) -> int:
    return 3 if role == "super-admin" else 2


def role_for_scopes(
    allowed_sirap_ids: list[str],
    administered_sirap_ids: list[str],
    *,
    preserved_super_admin: bool = False,
) -> str:
    if preserved_super_admin:
        return "super-admin"
    administered = current_sirap_ids(administered_sirap_ids)
    if administered:
        return "sirap-admin"
    return "sirap-user" if current_sirap_ids(allowed_sirap_ids) else "user"


def scopes_match_role(
    role: str,
    allowed_sirap_ids: list[str],
    administered_sirap_ids: list[str],
) -> bool:
    allowed = current_sirap_ids(allowed_sirap_ids)
    administered = current_sirap_ids(administered_sirap_ids)
    if role == "super-admin":
        return True
    if role == "user":
        return not allowed and not administered
    if role == "sirap-user":
        return bool(allowed) and not administered
    if role == "sirap-admin":
        return bool(administered) and all(item in allowed for item in administered)
    return False


def normalize_grant_scopes(
    role: str,
    allowed_sirap_ids: list[str],
    administered_sirap_ids: list[str],
) -> tuple[str, list[str], list[str]]:
    if role not in APP_ROLES:
        raise BrokerError(422, "invalid_role", f"Unsupported role: {role}")
    allowed = current_sirap_ids(allowed_sirap_ids)
    administered = current_sirap_ids(administered_sirap_ids)
    if role == "super-admin":
        return role, allowed, administered
    if role == "sirap-admin":
        if not administered:
            raise BrokerError(
                422,
                "invalid_grant",
                "A SIRAP administrator needs at least one administered SIRAP.",
            )
        merged_allowed = list(dict.fromkeys([*allowed, *administered]))
        return role, merged_allowed, administered
    if role == "sirap-user":
        if not allowed:
            raise BrokerError(
                422,
                "invalid_grant",
                "A SIRAP user needs at least one SIRAP.",
            )
        return role, allowed, []
    return "user", [], []


def next_regional_read_grant(
    canonical_allowed: list[str],
    requested_allowed: list[str],
    actor_administered: list[str],
    current_role: str,
    target_administered: list[str],
) -> tuple[list[str], str]:
    actor_scope = set(current_sirap_ids(actor_administered))
    canonical = current_sirap_ids(canonical_allowed)
    requested = current_sirap_ids(requested_allowed)
    merged = list(
        dict.fromkeys(
            [
                *[item for item in canonical if item not in actor_scope],
                *[item for item in requested if item in actor_scope],
            ]
        )
    )
    next_role = role_for_scopes(
        merged,
        target_administered,
        preserved_super_admin=(current_role == "super-admin"),
    )
    return merged, next_role


def _iso_or_none(value: Any) -> str | None:
    ts = parse_timestamp(value)
    return ts.isoformat().replace("+00:00", "Z") if ts is not None else None


def _request_to_dict(row: dict[str, Any], *, status_override: str | None = None) -> dict[str, Any]:
    uid = str(row["uid"])
    sirap_id = str(row["sirap_id"])
    return {
        "id": f"{uid}_{sirap_id}",
        "uid": uid,
        "email": str(row["email"]),
        "displayName": str(row["display_name"] or row["email"]),
        "sirapId": sirap_id,
        "status": status_override or str(row["status"]),
        "reason": row["reason"] if isinstance(row.get("reason"), str) and row["reason"] else None,
        "requestedAt": _iso_or_none(row.get("requested_at")),
        "decidedAt": _iso_or_none(row.get("decided_at")),
        "decidedBy": str(row["decided_by"]) if row.get("decided_by") else None,
    }


def _scenario_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "solutionId": str(row["solution_id"]),
        "label": str(row["label"]),
        "solutionName": str(row["solution_name"]),
        "updatedAt": _iso_or_none(row.get("updated_at")) or "",
    }


class WorkspaceAccountService:
    """PostgreSQL-backed account, scenario, SIRAP request, and admin grant operations."""

    def __init__(
        self,
        *,
        db: Database,
        verifier: PostgresTokenVerifier,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = db
        self._verifier = verifier
        self._clock = clock

    def _now_db(self) -> Any:
        return format_timestamp(
            datetime.fromtimestamp(self._clock(), tz=timezone.utc),
            dialect=self._db.dialect,
        )

    def _require_session(self, bearer_token: str, *, require_totp: bool = False) -> VerifiedSessionIdentity:
        identity = self._verifier.verify_session(bearer_token)
        if require_totp and not identity.totp:
            raise BrokerError(
                403,
                "mfa_required",
                "Authenticator verification is required for this action.",
            )
        return identity

    def _load_active_actor(
        self,
        cur: Any,
        uid: str,
        *,
        require_admin: bool = False,
        require_super_admin: bool = False,
        require_sirap_id: str | None = None,
    ) -> dict[str, Any]:
        cur.execute("SELECT * FROM users WHERE uid = %s", (uid,))
        row = cur.fetchone()
        if row is None or row["status"] != "active":
            raise BrokerError(403, "account_inactive", "This account is not active.")
        view = user_view_from_row(row)
        is_super_admin = view.role == "super-admin"
        is_sirap_admin = bool(view.administered_sirap_ids)
        if require_super_admin and not is_super_admin:
            raise BrokerError(403, "super_admin_required", "Only super admins can perform this action.")
        if require_admin and not is_super_admin and not is_sirap_admin:
            raise BrokerError(403, "admin_required", "Only active administrators can perform this action.")
        if require_sirap_id is not None:
            if require_sirap_id not in SIRAP_ACCESS_REGION_IDS:
                raise BrokerError(422, "invalid_sirap", f"Unsupported SIRAP id: {require_sirap_id}")
            if not is_super_admin and require_sirap_id not in view.administered_sirap_ids:
                raise BrokerError(403, "sirap_admin_forbidden", "You cannot administer this SIRAP.")
        return {
            "row": row,
            "view": view,
            "is_super_admin": is_super_admin,
            "administered_sirap_ids": view.administered_sirap_ids,
        }

    def get_me(self, bearer_token: str) -> dict[str, Any]:
        identity = self._require_session(bearer_token, require_totp=False)
        with self._db.transaction() as cur:
            cur.execute("SELECT * FROM users WHERE uid = %s", (identity.uid,))
            row = cur.fetchone()
            if row is None:
                raise BrokerError(404, "user_not_found", "User account was not found.")
            cur.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM user_mfa_factors
                WHERE uid = %s AND factor_type = 'totp' AND status = 'active'
                """,
                (identity.uid,),
            )
            factor_row = cur.fetchone()
            has_active_totp = bool(factor_row and int(factor_row["cnt"]) > 0)
            view = user_view_from_row(row)
            return {
                "user": view.to_dict(),
                "totpVerified": identity.totp,
                "hasActiveTotpFactor": has_active_totp,
                "authenticatorSetupRecorded": view.mfa_enrolled_at is not None,
            }

    # ------------------------------------------------------------------
    # Saved solution scenarios
    # ------------------------------------------------------------------

    def list_saved_scenarios(self, bearer_token: str) -> list[dict[str, Any]]:
        identity = self._require_session(bearer_token, require_totp=True)
        with self._db.transaction() as cur:
            cur.execute(
                """
                SELECT id, solution_id, label, solution_name, updated_at
                FROM saved_solution_scenarios
                WHERE uid = %s
                ORDER BY updated_at DESC
                LIMIT %s
                """,
                (identity.uid, MAX_SAVED_SOLUTION_SCENARIOS),
            )
            return [_scenario_to_dict(row) for row in cur.fetchall()]

    def upsert_saved_scenario(
        self,
        bearer_token: str,
        *,
        scenario_id: str,
        solution_id: str,
        label: str,
        solution_name: str,
        updated_at: str | None = None,
    ) -> dict[str, Any]:
        identity = self._require_session(bearer_token, require_totp=True)
        clean_id = scenario_id.strip()
        clean_solution_id = solution_id.strip()
        clean_label = label.strip()
        clean_solution_name = solution_name.strip()
        if not clean_id or len(clean_id) > 128 or "/" in clean_id:
            raise BrokerError(422, "invalid_scenario", "Invalid scenario id.")
        if not clean_solution_id or len(clean_solution_id) > 128:
            raise BrokerError(422, "invalid_scenario", "Invalid solution id.")
        if not clean_label or len(clean_label) > 80:
            raise BrokerError(422, "invalid_scenario", "Label must be 1 to 80 characters.")
        if not clean_solution_name or len(clean_solution_name) > 255:
            raise BrokerError(422, "invalid_scenario", "Invalid solution name.")

        ts = parse_timestamp(updated_at) if updated_at else None
        if ts is None:
            ts = datetime.fromtimestamp(self._clock(), tz=timezone.utc)
        ts_db = format_timestamp(ts, dialect=self._db.dialect)

        with self._db.transaction() as cur:
            cur.execute(
                """
                INSERT INTO saved_solution_scenarios (uid, id, solution_id, label, solution_name, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (uid, id) DO UPDATE SET
                    solution_id = EXCLUDED.solution_id,
                    label = EXCLUDED.label,
                    solution_name = EXCLUDED.solution_name,
                    updated_at = EXCLUDED.updated_at
                """,
                (identity.uid, clean_id, clean_solution_id, clean_label, clean_solution_name, ts_db),
            )
            cur.execute(
                """
                SELECT id, solution_id, label, solution_name, updated_at
                FROM saved_solution_scenarios
                WHERE uid = %s AND id = %s
                """,
                (identity.uid, clean_id),
            )
            row = cur.fetchone()
            assert row is not None
            return _scenario_to_dict(row)

    def delete_saved_scenario(self, bearer_token: str, scenario_id: str) -> None:
        identity = self._require_session(bearer_token, require_totp=True)
        with self._db.transaction() as cur:
            cur.execute(
                "DELETE FROM saved_solution_scenarios WHERE uid = %s AND id = %s",
                (identity.uid, scenario_id),
            )

    # ------------------------------------------------------------------
    # SIRAP access requests (own)
    # ------------------------------------------------------------------

    def list_own_sirap_requests(self, bearer_token: str) -> list[dict[str, Any]]:
        identity = self._require_session(bearer_token, require_totp=False)
        with self._db.transaction() as cur:
            cur.execute(
                """
                SELECT * FROM sirap_access_requests
                WHERE uid = %s
                ORDER BY requested_at DESC
                """,
                (identity.uid,),
            )
            return [_request_to_dict(row) for row in cur.fetchall()]

    def submit_own_sirap_requests(
        self,
        bearer_token: str,
        *,
        sirap_ids: list[str],
        reason: str | None = None,
    ) -> list[dict[str, Any]]:
        identity = self._require_session(bearer_token, require_totp=True)
        unique_ids = current_sirap_ids(sirap_ids)
        if not unique_ids:
            raise BrokerError(422, "invalid_sirap", "Select at least one valid SIRAP.")
        clean_reason = reason.strip() if isinstance(reason, str) and reason.strip() else None
        now_db = self._now_db()

        with self._db.transaction() as cur:
            actor = self._load_active_actor(cur, identity.uid)
            view = actor["view"]
            for sirap_id in unique_ids:
                cur.execute(
                    "SELECT status FROM sirap_access_requests WHERE uid = %s AND sirap_id = %s",
                    (identity.uid, sirap_id),
                )
                existing = cur.fetchone()
                if existing is not None:
                    existing_status = str(existing["status"])
                    if existing_status == "pending":
                        raise BrokerError(
                            409,
                            "request_already_pending",
                            f"You already have a pending request for {sirap_id}.",
                        )
                    if existing_status == "approved" and sirap_id in view.allowed_sirap_ids:
                        raise BrokerError(
                            409,
                            "sirap_already_granted",
                            f"You already have access to {sirap_id}.",
                        )

                cur.execute(
                    """
                    INSERT INTO sirap_access_requests (
                        uid, sirap_id, email, display_name, status, reason,
                        requested_at, updated_at, decided_at, decided_by
                    ) VALUES (%s, %s, %s, %s, 'pending', %s, %s, %s, NULL, NULL)
                    ON CONFLICT (uid, sirap_id) DO UPDATE SET
                        email = EXCLUDED.email,
                        display_name = EXCLUDED.display_name,
                        status = 'pending',
                        reason = EXCLUDED.reason,
                        requested_at = EXCLUDED.requested_at,
                        updated_at = EXCLUDED.updated_at,
                        decided_at = NULL,
                        decided_by = NULL
                    """,
                    (
                        identity.uid,
                        sirap_id,
                        view.email,
                        view.display_name,
                        clean_reason,
                        now_db,
                        now_db,
                    ),
                )
            cur.execute(
                """
                SELECT * FROM sirap_access_requests
                WHERE uid = %s
                ORDER BY requested_at DESC
                """,
                (identity.uid,),
            )
            return [_request_to_dict(row) for row in cur.fetchall()]

    # ------------------------------------------------------------------
    # Admin user management & SIRAP decisions
    # ------------------------------------------------------------------

    def list_active_users_for_admin(self, bearer_token: str) -> list[dict[str, Any]]:
        identity = self._require_session(bearer_token, require_totp=True)
        with self._db.transaction() as cur:
            actor = self._load_active_actor(cur, identity.uid, require_admin=True)
            cur.execute("SELECT * FROM users WHERE status = 'active'")
            all_active = [user_view_from_row(row) for row in cur.fetchall()]

            if actor["is_super_admin"]:
                selected = all_active
            else:
                admin_scopes = set(actor["administered_sirap_ids"])
                cur.execute(
                    "SELECT uid, sirap_id FROM sirap_access_requests WHERE status = 'pending'"
                )
                pending_uids = {
                    str(r["uid"])
                    for r in cur.fetchall()
                    if str(r["sirap_id"]) in admin_scopes
                }
                selected = [
                    u
                    for u in all_active
                    if u.role != "super-admin"
                    and (
                        any(s in admin_scopes for s in u.allowed_sirap_ids)
                        or u.uid in pending_uids
                    )
                ]

            selected.sort(key=lambda u: (u.display_name or u.email or u.uid).casefold())
            return [u.to_dict() for u in selected]

    def update_user_access_super_admin(
        self,
        bearer_token: str,
        target_uid: str,
        *,
        role: str,
        allowed_sirap_ids: list[str],
        administered_sirap_ids: list[str],
    ) -> dict[str, Any]:
        identity = self._require_session(bearer_token, require_totp=True)
        norm_role, norm_allowed, norm_administered = normalize_grant_scopes(
            role,
            allowed_sirap_ids,
            administered_sirap_ids,
        )
        norm_tier = role_to_tier(norm_role)
        now_db = self._now_db()

        with self._db.transaction() as cur:
            self._load_active_actor(cur, identity.uid, require_super_admin=True)
            cur.execute("SELECT * FROM users WHERE uid = %s", (target_uid,))
            target = cur.fetchone()
            if target is None:
                raise BrokerError(404, "user_not_found", "User account was not found.")
            cur.execute(
                """
                UPDATE users
                SET role = %s,
                    tier = %s,
                    allowed_sirap_ids = %s,
                    administered_sirap_ids = %s,
                    updated_at = %s,
                    updated_by = %s
                WHERE uid = %s
                """,
                (
                    norm_role,
                    norm_tier,
                    encode_string_list(norm_allowed, dialect=self._db.dialect),
                    encode_string_list(norm_administered, dialect=self._db.dialect),
                    now_db,
                    identity.uid,
                    target_uid,
                ),
            )
            cur.execute("SELECT * FROM users WHERE uid = %s", (target_uid,))
            updated = cur.fetchone()
            assert updated is not None
            return user_view_from_row(updated).to_dict()

    def update_regional_user_access(
        self,
        bearer_token: str,
        target_uid: str,
        *,
        allowed_sirap_ids: list[str],
    ) -> dict[str, Any]:
        identity = self._require_session(bearer_token, require_totp=True)
        now_db = self._now_db()

        with self._db.transaction() as cur:
            actor = self._load_active_actor(cur, identity.uid, require_admin=True)
            if actor["is_super_admin"]:
                raise BrokerError(
                    400,
                    "use_super_admin_access_endpoint",
                    "Use the super-admin access update path for global permissions.",
                )

            cur.execute("SELECT * FROM users WHERE uid = %s", (target_uid,))
            target_row = cur.fetchone()
            if target_row is None or target_row["status"] != "active":
                raise BrokerError(404, "account_inactive", "That user does not have an active account.")
            target_view = user_view_from_row(target_row)
            if target_view.role == "super-admin":
                raise BrokerError(403, "super_admin_protected", "Only a super admin can change that account.")

            actor_scopes = actor["administered_sirap_ids"]
            next_allowed, next_role = next_regional_read_grant(
                target_view.allowed_sirap_ids,
                allowed_sirap_ids,
                actor_scopes,
                target_view.role,
                target_view.administered_sirap_ids,
            )
            if not scopes_match_role(next_role, next_allowed, target_view.administered_sirap_ids):
                raise BrokerError(
                    422,
                    "invalid_grant",
                    "SIRAP administrators keep read access to every SIRAP they administer.",
                )

            # Enforce sirapAdminMayChangeAccessOf from firestore.rules
            granted = [s for s in next_allowed if s not in target_view.allowed_sirap_ids]
            has_overlap = any(s in actor_scopes for s in target_view.allowed_sirap_ids)
            if not has_overlap:
                cur.execute(
                    "SELECT sirap_id FROM sirap_access_requests WHERE uid = %s AND status = 'pending'",
                    (target_uid,),
                )
                pending_siraps = {str(r["sirap_id"]) for r in cur.fetchall()}
                if granted:
                    if not all(s in pending_siraps for s in granted):
                        raise BrokerError(
                            403,
                            "pending_request_required",
                            "A pending SIRAP access request is required to grant regional access.",
                        )
                elif not any(s in pending_siraps for s in actor_scopes):
                    raise BrokerError(
                        403,
                        "sirap_admin_forbidden",
                        "You cannot modify access for a user outside your administered regions.",
                    )

            cur.execute(
                """
                UPDATE users
                SET allowed_sirap_ids = %s,
                    role = %s,
                    tier = %s,
                    updated_at = %s,
                    updated_by = %s
                WHERE uid = %s
                """,
                (
                    encode_string_list(next_allowed, dialect=self._db.dialect),
                    next_role,
                    role_to_tier(next_role),
                    now_db,
                    identity.uid,
                    target_uid,
                ),
            )
            cur.execute("SELECT * FROM users WHERE uid = %s", (target_uid,))
            updated = cur.fetchone()
            assert updated is not None
            return user_view_from_row(updated).to_dict()

    def list_sirap_requests_for_admin(self, bearer_token: str) -> list[dict[str, Any]]:
        identity = self._require_session(bearer_token, require_totp=True)
        with self._db.transaction() as cur:
            actor = self._load_active_actor(cur, identity.uid, require_admin=True)
            cur.execute("SELECT * FROM sirap_access_requests ORDER BY requested_at DESC")
            rows = cur.fetchall()
            if not actor["is_super_admin"]:
                scopes = set(actor["administered_sirap_ids"])
                return [_request_to_dict(r) for r in rows if str(r["sirap_id"]) in scopes]

            cur.execute("SELECT uid, allowed_sirap_ids FROM users")
            allowed_by_uid = {
                str(u["uid"]): set(decode_string_list(u.get("allowed_sirap_ids")))
                for u in cur.fetchall()
            }
            result: list[dict[str, Any]] = []
            for r in rows:
                uid = str(r["uid"])
                sirap_id = str(r["sirap_id"])
                status = str(r["status"])
                override = (
                    "denied"
                    if status == "approved" and sirap_id not in allowed_by_uid.get(uid, set())
                    else None
                )
                result.append(_request_to_dict(r, status_override=override))
            return result

    def decide_sirap_request(
        self,
        bearer_token: str,
        *,
        target_uid: str,
        sirap_id: str,
        decision: str,
    ) -> dict[str, Any]:
        if decision not in {"approved", "denied"}:
            raise BrokerError(422, "invalid_decision", "Decision must be approved or denied.")
        identity = self._require_session(bearer_token, require_totp=True)
        if decision == "approved" and target_uid == identity.uid:
            raise BrokerError(
                403,
                "self_approval_forbidden",
                "Administrators cannot approve their own SIRAP access request.",
            )
        now_db = self._now_db()

        with self._db.transaction() as cur:
            self._load_active_actor(cur, identity.uid, require_admin=True, require_sirap_id=sirap_id)
            cur.execute("SELECT * FROM users WHERE uid = %s", (target_uid,))
            target_row = cur.fetchone()
            if target_row is None or target_row["status"] != "active":
                raise BrokerError(404, "account_inactive", "That person does not have an active account.")
            cur.execute(
                "SELECT * FROM sirap_access_requests WHERE uid = %s AND sirap_id = %s",
                (target_uid, sirap_id),
            )
            req_row = cur.fetchone()
            if req_row is None:
                raise BrokerError(404, "request_not_found", "SIRAP access request was not found.")
            current_status = str(req_row["status"])
            allowed_transition = (
                (current_status == "pending" and decision in {"approved", "denied"})
                or (current_status == "approved" and decision == "denied")
            )
            if not allowed_transition:
                raise BrokerError(
                    409,
                    "invalid_request_state",
                    f"Cannot transition request from {current_status} to {decision}.",
                )

            target_view = user_view_from_row(target_row)
            current_allowed = current_sirap_ids(target_view.allowed_sirap_ids)
            if decision == "approved":
                next_allowed = list(dict.fromkeys([*current_allowed, sirap_id]))
            else:
                next_allowed = [item for item in current_allowed if item != sirap_id]

            next_role = role_for_scopes(
                next_allowed,
                target_view.administered_sirap_ids,
                preserved_super_admin=(target_view.role == "super-admin"),
            )
            if not scopes_match_role(next_role, next_allowed, target_view.administered_sirap_ids):
                raise BrokerError(
                    422,
                    "invalid_grant",
                    "SIRAP administrators keep read access to every SIRAP they administer. Change that role before removing it.",
                )

            cur.execute(
                """
                UPDATE sirap_access_requests
                SET status = %s, decided_at = %s, decided_by = %s, updated_at = %s
                WHERE uid = %s AND sirap_id = %s
                """,
                (decision, now_db, identity.uid, now_db, target_uid, sirap_id),
            )
            cur.execute(
                """
                UPDATE users
                SET allowed_sirap_ids = %s,
                    role = %s,
                    tier = %s,
                    updated_at = %s,
                    updated_by = %s
                WHERE uid = %s
                """,
                (
                    encode_string_list(next_allowed, dialect=self._db.dialect),
                    next_role,
                    role_to_tier(next_role),
                    now_db,
                    identity.uid,
                    target_uid,
                ),
            )
            cur.execute(
                "SELECT * FROM sirap_access_requests WHERE uid = %s AND sirap_id = %s",
                (target_uid, sirap_id),
            )
            updated_req = cur.fetchone()
            assert updated_req is not None
            return _request_to_dict(updated_req)

    def revoke_user_sirap_access(
        self,
        bearer_token: str,
        *,
        target_uid: str,
        sirap_id: str,
    ) -> dict[str, str]:
        identity = self._require_session(bearer_token, require_totp=True)
        now_db = self._now_db()

        with self._db.transaction() as cur:
            actor = self._load_active_actor(cur, identity.uid, require_admin=True, require_sirap_id=sirap_id)
            cur.execute("SELECT * FROM users WHERE uid = %s FOR UPDATE", (target_uid,))
            target_row = cur.fetchone()
            target_view = user_view_from_row(target_row) if target_row is not None else None
            # One answer for "no such person", "not in this region" and "super admin", so a
            # regional admin learns nothing about people outside the region.
            if (
                target_view is None
                or sirap_id not in target_view.allowed_sirap_ids
                or (target_view.role == "super-admin" and not actor["is_super_admin"])
            ):
                raise BrokerError(404, "access_not_found", "That person does not have access to this SIRAP.")
            next_allowed = [item for item in current_sirap_ids(target_view.allowed_sirap_ids) if item != sirap_id]
            next_role = role_for_scopes(
                next_allowed,
                target_view.administered_sirap_ids,
                preserved_super_admin=(target_view.role == "super-admin"),
            )
            if not scopes_match_role(next_role, next_allowed, target_view.administered_sirap_ids):
                raise BrokerError(
                    422,
                    "invalid_grant",
                    "SIRAP administrators keep read access to every SIRAP they administer. Change that role before removing it.",
                )

            cur.execute(
                """
                UPDATE users
                SET allowed_sirap_ids = %s,
                    role = %s,
                    tier = %s,
                    updated_at = %s,
                    updated_by = %s
                WHERE uid = %s
                """,
                (
                    encode_string_list(next_allowed, dialect=self._db.dialect),
                    next_role,
                    role_to_tier(next_role),
                    now_db,
                    identity.uid,
                    target_uid,
                ),
            )
            cur.execute(
                """
                UPDATE sirap_access_requests
                SET status = 'denied', decided_at = %s, decided_by = %s, updated_at = %s
                WHERE uid = %s AND sirap_id = %s AND status = 'approved'
                """,
                (now_db, identity.uid, now_db, target_uid, sirap_id),
            )
        return {"uid": target_uid, "sirapId": sirap_id, "status": "revoked"}
