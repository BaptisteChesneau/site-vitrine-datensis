"""Database migration for the DATENSIS Expert enterprise module."""

from app.database import begin_write


def migrate_enterprise(db):
    """Create the complementary enterprise information table."""

    begin_write(db, "schema")

    try:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS client_companies (
                user_id BIGINT NOT NULL PRIMARY KEY,

                ape_code TEXT NOT NULL DEFAULT '',

                closing_day INTEGER,

                closing_month INTEGER,

                created_at TEXT NOT NULL,

                updated_at TEXT NOT NULL,

                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE,

                CHECK (
                    closing_day IS NULL
                    OR closing_day BETWEEN 1 AND 31
                ),

                CHECK (
                    closing_month IS NULL
                    OR closing_month BETWEEN 1 AND 12
                ),

                CHECK (
                    (
                        closing_day IS NULL
                        AND closing_month IS NULL
                    )
                    OR
                    (
                        closing_day IS NOT NULL
                        AND closing_month IS NOT NULL
                    )
                )
            )
            """
        )

        db.commit()

    except Exception:
        db.rollback()
        raise
