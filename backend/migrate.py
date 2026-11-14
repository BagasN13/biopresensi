"""CLI migrasi schema MySQL/MariaDB untuk BioPresensi.

Contoh:
    backend\\.venv\\Scripts\\python.exe backend\\migrate.py
    backend\\.venv\\Scripts\\python.exe backend\\migrate.py --status

Kredensial dibaca dari backend/.env (DB_HOST, DB_PORT, DB_NAME, DB_USER,
DB_PASSWORD). Database dibuat otomatis bila belum ada.
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

import pymysql
from pymysql.cursors import DictCursor

from config import Config

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def _base_connect(**extra):
    return pymysql.connect(
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
        **extra,
    )


def ensure_database():
    connection = _base_connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{Config.DB_NAME}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
            )
    finally:
        connection.close()


def connect():
    return _base_connect(database=Config.DB_NAME, cursorclass=DictCursor)


def read_statements(path):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    cleaned = [
        line for line in lines if not line.strip().startswith("--")
    ]
    sql = "\n".join(cleaned)
    return [statement.strip() for statement in sql.split(";") if statement.strip()]


def ensure_history(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version VARCHAR(64) NOT NULL PRIMARY KEY,"
            " applied_at DATETIME NOT NULL"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 "
            "COLLATE=utf8mb4_general_ci"
        )


def applied_versions(connection):
    with connection.cursor() as cursor:
        cursor.execute("SELECT version FROM schema_migrations ORDER BY version")
        return {row["version"] for row in cursor.fetchall()}


def apply_pending(connection):
    ensure_history(connection)
    done = applied_versions(connection)
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    applied = []
    skipped = []
    for path in files:
        version = path.stem
        if version in done:
            skipped.append(version)
            continue
        statements = read_statements(path)
        with connection.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
            cursor.execute(
                "INSERT INTO schema_migrations (version, applied_at) "
                "VALUES (%s, %s)",
                (version, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
        applied.append((version, len(statements)))
    return applied, skipped


def list_tables(connection):
    with connection.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        return [list(row.values())[0] for row in cursor.fetchall()]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Migrasi schema MySQL BioPresensi")
    parser.add_argument(
        "--status",
        action="store_true",
        help="Tampilkan tabel dan migrasi yang sudah diterapkan, tanpa mengubah apa pun",
    )
    args = parser.parse_args(argv)

    try:
        ensure_database()
        connection = connect()
    except pymysql.err.OperationalError as error:
        print(f"Gagal terhubung ke MySQL: {error}", file=sys.stderr)
        print(
            "Pastikan MySQL XAMPP berjalan dan DB_HOST/DB_USER/DB_PASSWORD di "
            "backend/.env benar (default: 127.0.0.1, root, tanpa password).",
            file=sys.stderr,
        )
        return 1

    try:
        ensure_history(connection)
        if args.status:
            done = sorted(applied_versions(connection))
            print(f"Database : {Config.DB_NAME}")
            print(f"Migrasi  : {', '.join(done) if done else '(belum ada)'}")
            print("Tabel    :")
            for table in list_tables(connection):
                print(f"  - {table}")
            return 0

        applied, skipped = apply_pending(connection)
        print(f"Database : {Config.DB_NAME} ({Config.DB_HOST}:{Config.DB_PORT})")
        if applied:
            for version, count in applied:
                print(f"  diterapkan: {version} ({count} statement)")
        else:
            print("  tidak ada migrasi baru")
        if skipped:
            print(f"  dilewati  : {', '.join(skipped)}")
        print("Tabel    :")
        for table in list_tables(connection):
            print(f"  - {table}")
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
