from database.database import get_connection


conn = get_connection()
cursor = conn.cursor()

try:
    # Temporarily disable foreign-key checking
    cursor.execute("PRAGMA foreign_keys = OFF")

    # Get every application table
    cursor.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        AND name NOT LIKE 'sqlite_%'
        """
    )

    tables = [
        row[0]
        for row in cursor.fetchall()
    ]

    print("Tables found:")

    for table in tables:
        print(" -", table)

    print()
    confirmation = input(
        "Type RESET to delete ALL database records: "
    )

    if confirmation != "RESET":
        print("Cancelled.")
        raise SystemExit

    # Delete records from every table
    for table in tables:

        cursor.execute(
            f'DELETE FROM "{table}"'
        )

        print(
            f"Cleared: {table}"
        )

    # Reset AUTOINCREMENT counters if sqlite_sequence exists
    cursor.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        AND name = 'sqlite_sequence'
        """
    )

    if cursor.fetchone():

        cursor.execute(
            "DELETE FROM sqlite_sequence"
        )

        print(
            "Reset ID counters."
        )

    conn.commit()

    print()
    print(
        "DATABASE RESET SUCCESSFULLY."
    )

finally:
    conn.close()