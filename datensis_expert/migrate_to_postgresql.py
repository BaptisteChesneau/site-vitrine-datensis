from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
from getpass import getpass
from pathlib import Path

import psycopg
from psycopg import sql

# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
SQLITE_DATABASE = BASE_DIR / "instance" / "expert.sqlite3"

# Ordre respectant les dépendances entre les tables.
TABLES = (
    "users",
    "cabinet_admins",
    "notification_preferences",
    "documents",
    "tasks",
    "messages",
    "totp_accounts",
    "totp_recovery",
)

# Requêtes SQLite fixes pour empêcher les injections SQL.
SQLITE_SELECT_QUERIES = {
    "users": "SELECT * FROM users",
    "cabinet_admins": "SELECT * FROM cabinet_admins",
    "notification_preferences": "SELECT * FROM notification_preferences",
    "documents": "SELECT * FROM documents",
    "tasks": "SELECT * FROM tasks",
    "messages": "SELECT * FROM messages",
    "totp_accounts": "SELECT * FROM totp_accounts",
    "totp_recovery": "SELECT * FROM totp_recovery",
}

# Tables possédant un identifiant auto-incrémenté.
IDENTITY_TABLES = (
    "users",
    "cabinet_admins",
    "documents",
    "tasks",
    "messages",
    "password_reset_tokens",
)

# Données temporaires volontairement exclues.
EXCLUDED_TABLES = (
    "login_attempts",
    "otp_attempt_limits",
    "password_reset_tokens",
    "totp_recovery_display",
)


# ============================================================
# ARGUMENTS
# ============================================================


def parse_arguments() -> argparse.Namespace:
    """Détermine le mode d'exécution de la migration."""
    parser = argparse.ArgumentParser(
        description="Migration DATENSIS Expert vers PostgreSQL."
    )

    modes = parser.add_mutually_exclusive_group(required=True)

    modes.add_argument(
        "--dry-run",
        action="store_true",
        help="Simule la migration sans enregistrer les données.",
    )

    modes.add_argument(
        "--apply",
        action="store_true",
        help="Applique définitivement la migration.",
    )

    return parser.parse_args()


# ============================================================
# CONNEXION SQLITE
# ============================================================


def connect_sqlite() -> sqlite3.Connection:
    """Ouvre la base SQLite exclusivement en lecture seule."""
    if not SQLITE_DATABASE.is_file():
        raise FileNotFoundError("La base SQLite locale est introuvable.")

    connection = sqlite3.connect(
        f"{SQLITE_DATABASE.as_uri()}?mode=ro",
        uri=True,
    )

    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    connection.execute("BEGIN")

    return connection


def verify_sqlite(connection: sqlite3.Connection) -> None:
    """Vérifie l'intégrité de la base SQLite."""
    result = connection.execute("PRAGMA integrity_check").fetchone()

    if result is None or result[0] != "ok":
        raise RuntimeError("La vérification d'intégrité SQLite a échoué.")

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()

    if violations:
        raise RuntimeError("Des relations SQLite sont invalides.")

    print("[OK] Intégrité SQLite vérifiée.")


# ============================================================
# CONNEXION POSTGRESQL
# ============================================================


def connect_postgresql() -> psycopg.Connection:
    """Ouvre une connexion PostgreSQL sécurisée."""
    database_url = getpass("External Database URL : ").strip()

    if not database_url.startswith(("postgresql://", "postgres://")):
        raise ValueError("Le format de l'URL PostgreSQL est invalide.")

    connection = psycopg.connect(
        database_url,
        sslmode="require",
        connect_timeout=10,
    )

    print("[OK] Connexion PostgreSQL établie.")

    return connection


# ============================================================
# STRUCTURE DES TABLES
# ============================================================


def sqlite_columns(
    connection: sqlite3.Connection,
    table: str,
) -> list[str]:
    """Récupère les colonnes d'une table SQLite."""
    if table not in TABLES:
        raise ValueError("Table SQLite non autorisée.")

    rows = connection.execute(
        "SELECT name FROM pragma_table_info(?) ORDER BY cid",
        (table,),
    ).fetchall()

    if not rows:
        raise RuntimeError(f"Table SQLite introuvable : {table}")

    return [row["name"] for row in rows]


def postgresql_columns(
    connection: psycopg.Connection,
    table: str,
) -> list[str]:
    """Récupère les colonnes d'une table PostgreSQL."""
    rows = connection.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table,),
    ).fetchall()

    if not rows:
        raise RuntimeError(f"Table PostgreSQL introuvable : {table}")

    return [row[0] for row in rows]


def verify_schema(
    source: sqlite3.Connection,
    destination: psycopg.Connection,
) -> None:
    """Vérifie la compatibilité des colonnes."""
    for table in TABLES:
        source_columns = set(sqlite_columns(source, table))

        destination_columns = set(postgresql_columns(destination, table))

        if source_columns != destination_columns:
            raise RuntimeError(f"Structure incompatible : {table}")

        print(f"[OK] Structure compatible : {table}")


# ============================================================
# PROTECTION CONTRE LES DOUBLONS
# ============================================================


def lock_destination(
    connection: psycopg.Connection,
) -> None:
    """Empêche les écritures concurrentes pendant le transfert."""
    tables = TABLES + EXCLUDED_TABLES

    identifiers = sql.SQL(", ").join(
        sql.Identifier("public", table) for table in tables
    )

    connection.execute("SET LOCAL lock_timeout = '10s'")

    connection.execute(
        sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(identifiers)
    )


def count_postgresql(
    connection: psycopg.Connection,
    table: str,
) -> int:
    """Compte les enregistrements PostgreSQL."""
    query = sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier("public", table))

    row = connection.execute(query).fetchone()

    if row is None:
        raise RuntimeError(f"Comptage impossible : {table}")

    return int(row[0])


def verify_destination_empty(
    connection: psycopg.Connection,
) -> None:
    """Refuse toute migration vers une base déjà remplie."""
    for table in TABLES + EXCLUDED_TABLES:
        total = count_postgresql(
            connection,
            table,
        )

        if total != 0:
            raise RuntimeError(
                f"La table {table} contient déjà {total} enregistrement(s)."
            )

    print("[OK] Base PostgreSQL vide.")


# ============================================================
# MIGRATION DES DONNÉES
# ============================================================


def migrate_table(
    source: sqlite3.Connection,
    destination: psycopg.Connection,
    table: str,
) -> int:
    """Transfère les données sans modifier leur contenu."""
    columns = sqlite_columns(
        source,
        table,
    )

    if table not in SQLITE_SELECT_QUERIES:
        raise ValueError("Table SQLite non autorisée.")

    rows = source.execute(SQLITE_SELECT_QUERIES[table]).fetchall()

    query = sql.SQL(
        """
        INSERT INTO {} ({})
        OVERRIDING SYSTEM VALUE
        VALUES ({})
        """
    ).format(
        sql.Identifier("public", table),
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )

    values = [tuple(row[column] for column in columns) for row in rows]

    with destination.cursor() as cursor:
        cursor.executemany(query, values)

    print(f"[OK] {table} : {len(values)} enregistrement(s).")

    return len(values)


# ============================================================
# SYNCHRONISATION DES IDENTIFIANTS
# ============================================================


def synchronize_sequences(
    connection: psycopg.Connection,
) -> None:
    """Synchronise les séquences après insertion des identifiants."""
    for table in IDENTITY_TABLES:
        sequence_row = connection.execute(
            """
            SELECT pg_get_serial_sequence(%s, 'id')
            """,
            (f"public.{table}",),
        ).fetchone()

        if not sequence_row or not sequence_row[0]:
            raise RuntimeError(f"Séquence introuvable : {table}")

        sequence_name = sequence_row[0]

        maximum_row = connection.execute(
            sql.SQL("SELECT COALESCE(MAX(id), 0) FROM {}").format(
                sql.Identifier("public", table)
            )
        ).fetchone()

        if maximum_row is None:
            raise RuntimeError(f"Identifiant maximal introuvable : {table}")

        next_id = max(int(maximum_row[0]) + 1, 1)

        # Récupération du nom exact de la séquence.
        metadata = connection.execute(
            """
            SELECT n.nspname, c.relname
            FROM pg_class AS c
            JOIN pg_namespace AS n
                ON n.oid = c.relnamespace
            WHERE c.oid = %s::regclass
              AND c.relkind = 'S'
            """,
            (sequence_name,),
        ).fetchone()

        if metadata is None:
            raise RuntimeError(f"Séquence invalide : {table}")

        # ALTER SEQUENCE RESTART est transactionnel.
        connection.execute(
            sql.SQL("ALTER SEQUENCE {} RESTART WITH {}").format(
                sql.Identifier(
                    metadata[0],
                    metadata[1],
                ),
                sql.Literal(next_id),
            )
        )

        print(f"[OK] Séquence {table} : prochain ID = {next_id}")


# ============================================================
# VÉRIFICATION DES DONNÉES
# ============================================================


def verify_migration(
    source: sqlite3.Connection,
    destination: psycopg.Connection,
    expected_counts: dict[str, int],
) -> None:
    """Compare les nombres et les contenus transférés."""
    for table, expected in expected_counts.items():
        actual = count_postgresql(
            destination,
            table,
        )

        if actual != expected:
            raise RuntimeError(f"Nombre incorrect pour {table} : {actual}/{expected}")

        columns = sqlite_columns(
            source,
            table,
        )

        if table not in SQLITE_SELECT_QUERIES:
            raise ValueError("Table SQLite non autorisée.")

        source_rows = source.execute(SQLITE_SELECT_QUERIES[table]).fetchall()

        query = sql.SQL("SELECT {} FROM {}").format(
            sql.SQL(", ").join(sql.Identifier(column) for column in columns),
            sql.Identifier("public", table),
        )

        destination_rows = destination.execute(query).fetchall()

        original = sorted(
            repr(tuple(row[column] for column in columns)) for row in source_rows
        )

        transferred = sorted(repr(tuple(row)) for row in destination_rows)

        if original != transferred:
            raise RuntimeError(f"Contenu différent pour {table}.")

        print(f"[OK] Vérification {table} : {actual}/{expected}")


# ============================================================
# EXÉCUTION PRINCIPALE
# ============================================================


def main() -> int:
    """Exécute la migration dans une transaction unique."""
    arguments = parse_arguments()

    print("=" * 60)
    print("DATENSIS EXPERT - MIGRATION POSTGRESQL")
    print("=" * 60)

    if arguments.dry_run:
        print("Mode : SIMULATION")
    else:
        print("Mode : MIGRATION REELLE")

    try:
        with closing(connect_sqlite()) as source:
            verify_sqlite(source)

            with closing(connect_postgresql()) as destination:
                try:
                    lock_destination(destination)

                    verify_schema(
                        source,
                        destination,
                    )

                    verify_destination_empty(destination)

                    expected_counts: dict[str, int] = {}

                    print("\n--- TRANSFERT DES DONNEES ---")

                    for table in TABLES:
                        expected_counts[table] = migrate_table(
                            source,
                            destination,
                            table,
                        )

                    print("\n--- VERIFICATION ---")

                    verify_migration(
                        source,
                        destination,
                        expected_counts,
                    )

                    print("\n--- SEQUENCES POSTGRESQL ---")

                    synchronize_sequences(destination)

                    total = sum(expected_counts.values())

                    print(f"\nTotal : {total} enregistrement(s).")

                    if arguments.dry_run:
                        destination.rollback()

                        print("[OK] Simulation réussie.")

                        print("[OK] Transaction annulée.")

                        print("[OK] Aucune donnée enregistrée.")

                    else:
                        confirmation = input(
                            "\nConfirmer le transfert autorisé (MIGRER) : "
                        ).strip()

                        if confirmation != "MIGRER":
                            destination.rollback()

                            print("Migration annulée.")

                            return 1

                        destination.commit()

                        print("[OK] Migration terminée.")

                    print("[OK] Base SQLite préservée.")

                    return 0

                except Exception:
                    destination.rollback()
                    raise

    except KeyboardInterrupt:
        print("\nOpération interrompue.")
        return 1

    except (psycopg.Error, sqlite3.Error, OSError, RuntimeError, ValueError) as error:
        # Ne pas afficher les détails susceptibles de
        # contenir des identifiants ou des données privées.
        print(f"\n[ERREUR] {type(error).__name__}")

        if isinstance(error, RuntimeError):
            print(str(error))

        print("Migration non confirmée.")
        print("Vérifier l'état de la destination.")

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
