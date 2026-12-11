from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock

from ..db.database import Database, format_timestamp
from ..downloads.errors import BrokerError


class PostgresSecondFactorAdmin:
    """Read and revoke TOTP second factors and sessions directly in PostgreSQL."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def enrolled_second_factor_count(self, uid: str) -> int | None:
        try:
            with self._db.transaction() as cur:
                cur.execute("SELECT uid FROM users WHERE uid = %s", (uid,))
                if cur.fetchone() is None:
                    return None
                cur.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM user_mfa_factors
                    WHERE uid = %s AND factor_type = 'totp' AND status = 'active'
                    """,
                    (uid,),
                )
                row = cur.fetchone()
                return int(row["cnt"]) if row else 0
        except BrokerError:
            raise
        except Exception:
            raise BrokerError(
                503,
                "account_update_failed",
                "The account record could not be read. Try again.",
            ) from None

    def remove_second_factors_and_end_sessions(self, uid: str) -> None:
        now_db = format_timestamp(datetime.now(timezone.utc), dialect=self._db.dialect)
        try:
            with self._db.transaction() as cur:
                cur.execute(
                    """
                    UPDATE user_mfa_factors
                    SET status = 'revoked', revoked_at = %s
                    WHERE uid = %s AND status <> 'revoked'
                    """,
                    (now_db, uid),
                )
                cur.execute(
                    """
                    UPDATE user_sessions
                    SET revoked_at = %s
                    WHERE uid = %s AND revoked_at IS NULL
                    """,
                    (now_db, uid),
                )
        except BrokerError:
            raise
        except Exception:
            raise BrokerError(
                503,
                "account_update_failed",
                "The account record could not be updated. Try again.",
            ) from None


class PostgresAuthenticatorSetupRecords:
    """Clear users.mfa_enrolled_at in PostgreSQL when an admin resets an authenticator."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._lock = Lock()

    def forget_setup(self, uid: str) -> None:
        now_db = format_timestamp(datetime.now(timezone.utc), dialect=self._db.dialect)
        try:
            with self._lock:
                with self._db.transaction() as cur:
                    cur.execute(
                        """
                        UPDATE users
                        SET mfa_enrolled_at = NULL, updated_at = %s
                        WHERE uid = %s
                        """,
                        (now_db, uid),
                    )
        except BrokerError:
            raise
        except Exception:
            raise BrokerError(
                503,
                "account_update_failed",
                "The account record could not be updated. Try again.",
            ) from None
