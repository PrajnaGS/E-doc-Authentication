import sqlite3

def get_connection():

    conn = sqlite3.connect(
        "database/edoc.db",
        timeout=30,
        check_same_thread=False
    )

    conn.row_factory = sqlite3.Row

    return conn


def create_tables():

    conn = get_connection()

    cursor = conn.cursor()

    # ---------------- USERS ----------------

    # Users Table
    cursor.execute("""
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    fullname TEXT,

    gender TEXT,

    dob TEXT,

    age INTEGER,

    email TEXT,

    occupation TEXT,

    emergency_contact TEXT,

    address TEXT,

    city TEXT,

    state TEXT,

    pincode TEXT,

    mobile TEXT UNIQUE,

    password TEXT,

    transfer_pin TEXT
)
""")

# Signatures Table
    cursor.execute("""
CREATE TABLE IF NOT EXISTS signatures(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_mobile TEXT,
    signature TEXT
)
""")

# Requests Table
    cursor.execute("""
CREATE TABLE IF NOT EXISTS requests(

    id INTEGER PRIMARY KEY AUTOINCREMENT,

    application_no TEXT UNIQUE,

    user_mobile TEXT,

    applicant_name TEXT,

    file_type TEXT,

    details TEXT,

    request_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    stored_signature TEXT,

    verification_signature TEXT,

    video_signature TEXT,

    department_officer TEXT,
    vehicle_photo TEXT,

rc_book TEXT,

insurance TEXT,

pollution_certificate TEXT,

owner_aadhaar TEXT,

buyer_aadhaar TEXT,

    status TEXT DEFAULT 'Pending',

    remarks TEXT
)
""")

    # ---------------- DEPARTMENT OFFICERS ----------------

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS department(

        id INTEGER PRIMARY KEY AUTOINCREMENT,

        officer_name TEXT,

        dept_id TEXT UNIQUE,

        password TEXT

    )
    """)

    # ---------------- NOTIFICATIONS ----------------

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS notifications(

        id INTEGER PRIMARY KEY AUTOINCREMENT,

        user_mobile TEXT,

        message TEXT

    )
    """)

    conn.commit()

    conn.close()


create_tables()