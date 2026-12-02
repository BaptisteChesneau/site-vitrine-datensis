"""Database services for the DATENSIS Expert enterprise module."""

import re
from datetime import UTC, datetime

from .validators import validate_enterprise

USER_FIELDS = (
    "company_name",
    "siret",
    "legal_form",
    "activity",
    "address",
    "postal_code",
    "city",
    "country",
)

COMPLEMENTARY_FIELDS = (
    "ape_code",
    "closing_day",
    "closing_month",
)


def empty_enterprise():
    """Return the default enterprise information."""

    return {
        "company_name": "",
        "siren": "",
        "siret": "",
        "legal_form": "",
        "activity": "",
        "address": "",
        "postal_code": "",
        "city": "",
        "country": "",
        "ape_code": "",
        "closing_day": None,
        "closing_month": None,
        "created_at": None,
        "updated_at": None,
    }


def get_enterprise(db, user_id, reveal):
    """Retrieve and decrypt enterprise information."""

    row = db.execute(
        """
        SELECT
            u.company_name,
            u.siret,
            u.legal_form,
            u.activity,
            u.address,
            u.postal_code,
            u.city,
            u.country,
            c.ape_code,
            c.closing_day,
            c.closing_month,
            c.created_at,
            c.updated_at
        FROM users AS u
        LEFT JOIN client_companies AS c
            ON c.user_id = u.id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()

    if row is None:
        return None

    result = empty_enterprise()

    for field in USER_FIELDS:
        result[field] = reveal(row[field]) or ""

    result["ape_code"] = reveal(row["ape_code"]) or ""

    result["closing_day"] = row["closing_day"]
    result["closing_month"] = row["closing_month"]

    result["created_at"] = row["created_at"]
    result["updated_at"] = row["updated_at"]

    siret = result["siret"]

    if re.fullmatch(r"[0-9]{14}", siret):
        result["siren"] = siret[:9]

    return result


def save_enterprise(db, user_id, data, protect, reveal):
    """Validate, encrypt and save enterprise information."""

    try:
        # Serialize updates for the same client.
        locked = db.execute(
            """
            UPDATE users
            SET id = id
            WHERE id = ?
            """,
            (user_id,),
        )

        if locked.rowcount != 1:
            db.rollback()
            return None

        # Retrieve existing information.
        current = get_enterprise(db, user_id, reveal)

        if current is None:
            db.rollback()
            return None

        # Preserve fields that were not submitted.
        merged = {
            field: data.get(field, current[field])
            for field in (*USER_FIELDS, *COMPLEMENTARY_FIELDS)
        }

        # Validate the complete resulting dataset.
        validated = validate_enterprise(merged)

        now = datetime.now(UTC).isoformat()

        # Encrypt enterprise information.
        user_values = [
            protect(validated[field]) if validated[field] else ""
            for field in USER_FIELDS
        ]

        ape_code = protect(validated["ape_code"]) if validated["ape_code"] else ""

        # Update existing administrative information.
        db.execute(
            """
            UPDATE users
            SET
                company_name = ?,
                siret = ?,
                legal_form = ?,
                activity = ?,
                address = ?,
                postal_code = ?,
                city = ?,
                country = ?
            WHERE id = ?
            """,
            (*user_values, user_id),
        )

        # Insert or update complementary information.
        db.execute(
            """
            INSERT INTO client_companies (
                user_id,
                ape_code,
                closing_day,
                closing_month,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id)
            DO UPDATE SET
                ape_code = excluded.ape_code,
                closing_day = excluded.closing_day,
                closing_month = excluded.closing_month,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                ape_code,
                validated["closing_day"],
                validated["closing_month"],
                now,
                now,
            ),
        )

        result = get_enterprise(db, user_id, reveal)

        db.commit()

        return result

    except Exception:
        db.rollback()
        raise
