"""Idempotent ETL from Cloud Firestore (or exported JSON) to PostgreSQL.

Usage:
    python -m scripts.migrate_firestore_to_postgres --database-url "$DATABASE_URL"
    python -m scripts.migrate_firestore_to_postgres --database-url "$DATABASE_URL" --input-json ./firestore-export.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.accounts.workspace_service import current_sirap_ids, normalize_grant_scopes, role_to_tier
from app.db.database import Database, encode_string_list, format_timestamp, parse_timestamp
from app.downloads.access import SIRAP_ACCESS_REGION_IDS, read_app_role
from app.downloads.credentials import load_service_account_info


@dataclass
class MigrationSummary:
    users: int = 0
    inactive_users: int = 0
    sirap_requests: int = 0
    saved_scenarios: int = 0
    manifest_style_requests: int = 0


def _to_dt(value: Any, fallback: datetime) -> datetime:
    if value is None:
        return fallback
    if hasattr(value, "timestamp") and callable(value.timestamp) and not isinstance(value, datetime):
        return datetime.fromtimestamp(float(value.timestamp()), tz=timezone.utc)
    parsed = parse_timestamp(value)
    return parsed if parsed is not None else fallback


def migrate_snapshot(snapshot: dict[str, Any], db: Database) -> MigrationSummary:
    """Load an extracted Firestore snapshot dictionary into PostgreSQL/SQLite idempotently."""
    now = datetime.now(timezone.utc)
    summary = MigrationSummary()
    users: list[dict[str, Any]] = list(snapshot.get("users") or [])
    known_uids = {str(item.get("uid") or item.get("id")) for item in users if item.get("uid") or item.get("id")}

    with db.transaction() as cur:
        # Pass 1: upsert users with updated_by = NULL to avoid FK ordering issues.
        pending_updated_by: list[tuple[str, str]] = []
        for raw in users:
            uid = str(raw.get("uid") or raw.get("id") or "").strip()
            if not uid:
                continue
            email = str(raw.get("email") or "").strip() or f"{uid}@migrated.invalid"
            display_name = str(raw.get("displayName") or email).strip()
            # Firestore let in only accounts marked 'active'. Anything else stays locked out.
            status = "active" if raw.get("status") == "active" else "denied"
            raw_allowed = current_sirap_ids(list(raw.get("allowedSirapIds") or []))
            raw_administered = current_sirap_ids(list(raw.get("administeredSirapIds") or []))
            legacy_is_admin = bool(raw.get("isAdmin") is True or raw.get("isSuperAdmin") is True)
            inferred_role = read_app_role(
                raw.get("role"),
                tuple(raw_allowed),
                tuple(raw_administered),
                legacy_is_admin,
            )
            try:
                role, allowed, administered = normalize_grant_scopes(
                    inferred_role,
                    raw_allowed,
                    raw_administered,
                )
            except Exception:
                # Fall back to safe minimal scope if source document was malformed.
                role, allowed, administered = ("user", [], [])
            tier = role_to_tier(role)
            created_at = format_timestamp(_to_dt(raw.get("createdAt"), now), dialect=db.dialect)
            updated_at = format_timestamp(_to_dt(raw.get("updatedAt"), now), dialect=db.dialect)
            updated_by = raw.get("updatedBy")
            if isinstance(updated_by, str) and updated_by in known_uids:
                pending_updated_by.append((uid, updated_by))

            cur.execute(
                """
                INSERT INTO users (
                    uid, email, display_name, status, role, tier,
                    allowed_sirap_ids, administered_sirap_ids,
                    mfa_enrolled_at, created_at, updated_at, updated_by
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, %s, %s, NULL)
                ON CONFLICT (uid) DO UPDATE SET
                    email = EXCLUDED.email,
                    display_name = EXCLUDED.display_name,
                    status = EXCLUDED.status,
                    role = EXCLUDED.role,
                    tier = EXCLUDED.tier,
                    allowed_sirap_ids = EXCLUDED.allowed_sirap_ids,
                    administered_sirap_ids = EXCLUDED.administered_sirap_ids,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    uid,
                    email,
                    display_name,
                    status,
                    role,
                    tier,
                    encode_string_list(allowed, dialect=db.dialect),
                    encode_string_list(administered, dialect=db.dialect),
                    created_at,
                    updated_at,
                ),
            )
            summary.users += 1
            summary.inactive_users += status != "active"

        for uid, updated_by in pending_updated_by:
            cur.execute("UPDATE users SET updated_by = %s WHERE uid = %s", (updated_by, uid))

        for raw in snapshot.get("sirapAccessRequests") or []:
            uid = str(raw.get("uid") or "").strip()
            sirap_id = str(raw.get("sirapId") or "").strip()
            if uid not in known_uids or sirap_id not in SIRAP_ACCESS_REGION_IDS:
                continue
            status = str(raw.get("status") or "pending")
            if status not in {"pending", "approved", "denied"}:
                status = "pending"
            decided_by = raw.get("decidedBy")
            if not isinstance(decided_by, str) or decided_by not in known_uids:
                decided_by = None
            if status == "approved" and decided_by == uid:
                decided_by = None
            cur.execute(
                """
                INSERT INTO sirap_access_requests (
                    uid, sirap_id, email, display_name, status, reason,
                    requested_at, updated_at, decided_at, decided_by
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (uid, sirap_id) DO UPDATE SET
                    email = EXCLUDED.email,
                    display_name = EXCLUDED.display_name,
                    status = EXCLUDED.status,
                    reason = EXCLUDED.reason,
                    requested_at = EXCLUDED.requested_at,
                    updated_at = EXCLUDED.updated_at,
                    decided_at = EXCLUDED.decided_at,
                    decided_by = EXCLUDED.decided_by
                """,
                (
                    uid,
                    sirap_id,
                    str(raw.get("email") or ""),
                    str(raw.get("displayName") or raw.get("email") or uid),
                    status,
                    raw.get("reason") if isinstance(raw.get("reason"), str) else None,
                    format_timestamp(_to_dt(raw.get("requestedAt"), now), dialect=db.dialect),
                    format_timestamp(_to_dt(raw.get("updatedAt"), now), dialect=db.dialect),
                    format_timestamp(parse_timestamp(raw.get("decidedAt")), dialect=db.dialect)
                    if raw.get("decidedAt") is not None
                    else None,
                    decided_by,
                ),
            )
            summary.sirap_requests += 1

        for raw in snapshot.get("savedSolutionScenarios") or []:
            uid = str(raw.get("uid") or "").strip()
            scenario_id = str(raw.get("id") or "").strip()
            solution_id = str(raw.get("solutionId") or "").strip()
            label = str(raw.get("label") or "").strip()[:80]
            solution_name = str(raw.get("solutionName") or "").strip()
            if uid not in known_uids or not scenario_id or not solution_id or not label or not solution_name:
                continue
            cur.execute(
                """
                INSERT INTO saved_solution_scenarios (
                    uid, id, solution_id, label, solution_name, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (uid, id) DO UPDATE SET
                    solution_id = EXCLUDED.solution_id,
                    label = EXCLUDED.label,
                    solution_name = EXCLUDED.solution_name,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    uid,
                    scenario_id,
                    solution_id,
                    label,
                    solution_name,
                    format_timestamp(_to_dt(raw.get("updatedAt"), now), dialect=db.dialect),
                ),
            )
            summary.saved_scenarios += 1

        for raw in snapshot.get("manifestStyleRequests") or []:
            req_id = str(raw.get("id") or "").strip()
            if not req_id:
                continue
            status = str(raw.get("status") or "pending")
            if status not in {"pending", "published", "rejected"}:
                status = "pending"
            cur.execute(
                """
                INSERT INTO manifest_style_requests (
                    id, editor_name, source_manifest_url, base_manifest_version,
                    base_manifest_generated_at, diff_summary, style_changes, status,
                    created_by_uid, created_by_email, created_by_display_name,
                    created_at, updated_at, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    status = EXCLUDED.status,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    req_id,
                    str(raw.get("editorName") or ""),
                    str(raw.get("sourceManifestUrl") or ""),
                    raw.get("baseManifestVersion"),
                    raw.get("baseManifestGeneratedAt"),
                    json.dumps(raw.get("diffSummary") or {}),
                    json.dumps(raw.get("styleChanges") or {}),
                    status,
                    str(raw.get("createdByUid") or ""),
                    str(raw.get("createdByEmail") or ""),
                    raw.get("createdByDisplayName"),
                    format_timestamp(_to_dt(raw.get("createdAt"), now), dialect=db.dialect),
                    format_timestamp(_to_dt(raw.get("updatedAt"), now), dialect=db.dialect),
                    json.dumps({}),
                ),
            )
            summary.manifest_style_requests += 1

    return summary


def export_firestore_snapshot(project_id: str) -> dict[str, Any]:
    from google.cloud import firestore
    from google.oauth2 import service_account

    info = load_service_account_info(
        json_env="FIREBASE_SERVICE_ACCOUNT_JSON",
        file_env="DMT_FIREBASE_SERVICE_ACCOUNT_FILE",
    )
    creds = service_account.Credentials.from_service_account_info(info)
    client = firestore.Client(project=project_id, credentials=creds)

    users: list[dict[str, Any]] = []
    scenarios: list[dict[str, Any]] = []
    for doc in client.collection("users").stream():
        data = doc.to_dict() or {}
        data["uid"] = doc.id
        users.append(data)
        for subdoc in doc.reference.collection("savedSolutionScenarios").stream():
            subdata = subdoc.to_dict() or {}
            subdata["uid"] = doc.id
            subdata["id"] = subdata.get("id") or subdoc.id
            scenarios.append(subdata)

    sirap_requests = []
    for doc in client.collection("sirapAccessRequests").stream():
        data = doc.to_dict() or {}
        sirap_requests.append(data)

    manifest_requests = []
    for doc in client.collection("manifestStyleRequests").stream():
        data = doc.to_dict() or {}
        data["id"] = doc.id
        manifest_requests.append(data)

    return {
        "users": users,
        "sirapAccessRequests": sirap_requests,
        "savedSolutionScenarios": scenarios,
        "manifestStyleRequests": manifest_requests,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate Firestore data to PostgreSQL.")
    parser.add_argument("--database-url", required=True, help="Target PostgreSQL or SQLite URL.")
    parser.add_argument("--input-json", help="Optional JSON snapshot file instead of live Firestore.")
    parser.add_argument("--firebase-project-id", default="dises-decision-making-tool")
    args = parser.parse_args()

    if args.input_json:
        snapshot = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
    else:
        snapshot = export_firestore_snapshot(args.firebase_project_id)

    db = Database(args.database_url)
    try:
        summary = migrate_snapshot(snapshot, db)
    finally:
        db.close()

    print(
        f"Migrated users={summary.users} (not active: {summary.inactive_users}), sirap_requests={summary.sirap_requests}, "
        f"saved_scenarios={summary.saved_scenarios}, manifest_style_requests={summary.manifest_style_requests}"
    )


if __name__ == "__main__":
    main()
