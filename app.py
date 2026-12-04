from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    make_response,
    send_from_directory
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from database.database import get_connection
from signature_verification import compare_signatures

from datetime import datetime, date
from pathlib import Path

import os
import sqlite3
import uuid
import time
import secrets
import re
import requests
import hashlib
import base64

from dotenv import load_dotenv


# ============================================================
# ENVIRONMENT
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


BREVO_API_KEY = os.getenv("BREVO_API_KEY")

BREVO_SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL")

BREVO_SENDER_NAME = os.getenv(
    "BREVO_SENDER_NAME",
    "E-DOC"
)


print(
    "BREVO API KEY LOADED:",
    bool(BREVO_API_KEY)
)

print(
    "BREVO SENDER EMAIL:",
    BREVO_SENDER_EMAIL
)


# ============================================================
# FLASK APP
# ============================================================

app = Flask(__name__)


UPLOAD_FOLDER = BASE_DIR / "uploads"

UPLOAD_FOLDER.mkdir(
    parents=True,
    exist_ok=True
)

app.config["UPLOAD_FOLDER"] = str(
    UPLOAD_FOLDER
)


app.secret_key = os.getenv(
    "FLASK_SECRET_KEY",
    "dev-secret-change-this"
)
def ensure_user_history_support():

    conn = get_connection()

    try:
        cursor = conn.cursor()

        # Check current requests-table columns
        cursor.execute(
            "PRAGMA table_info(requests)"
        )

        columns = {
            row[1]
            for row in cursor.fetchall()
        }

        added_response_seen = False

        # Used for NEW response notification
        if "response_seen" not in columns:

            cursor.execute(
                """
                ALTER TABLE requests
                ADD COLUMN response_seen INTEGER DEFAULT 0
                """
            )

            added_response_seen = True

        # Stores when department gave final decision
        if "response_updated_at" not in columns:

            cursor.execute(
                """
                ALTER TABLE requests
                ADD COLUMN response_updated_at TEXT
                """
            )

        # Old Approved/Denied requests existed before this
        # notification feature, so don't mark all of them NEW.
        if added_response_seen:

            cursor.execute(
                """
                UPDATE requests
                SET response_seen = 1
                WHERE LOWER(COALESCE(status, ''))
                      IN ('approved', 'denied')
                """
            )

        # Automatically create a NEW notification whenever
        # status changes to Approved or Denied.
        cursor.execute(
            """
            CREATE TRIGGER IF NOT EXISTS
            requests_department_response_notification

            AFTER UPDATE OF status ON requests

            FOR EACH ROW

            WHEN
                LOWER(COALESCE(NEW.status, ''))
                    IN ('approved', 'denied')

                AND

                LOWER(COALESCE(OLD.status, ''))
                <>
                LOWER(COALESCE(NEW.status, ''))

            BEGIN

                UPDATE requests

                SET
                    response_seen = 0,
                    response_updated_at = CURRENT_TIMESTAMP

                WHERE id = NEW.id;

            END;
            """
        )

        conn.commit()

    finally:
        conn.close()

# ============================================================
# EMAIL - BREVO
# ============================================================

def send_email(to_email, subject, body):

    url = "https://api.brevo.com/v3/smtp/email"

    headers = {
        "accept": "application/json",
        "api-key": BREVO_API_KEY,
        "content-type": "application/json"
    }

    data = {
        "sender": {
            "name": BREVO_SENDER_NAME,
            "email": BREVO_SENDER_EMAIL
        },

        "to": [
            {
                "email": to_email
            }
        ],

        "subject": subject,

        "textContent": body
    }

    try:

        response = requests.post(
            url,
            headers=headers,
            json=data,
            timeout=15
        )

        print(
            "BREVO STATUS:",
            response.status_code
        )

        print(
            "BREVO RESPONSE:",
            response.text
        )

        response.raise_for_status()

        return True

    except Exception as e:

        print(
            "BREVO ERROR:",
            repr(e)
        )

        return False


# ============================================================
# IN-MEMORY DATA
# ============================================================

users = {}

departments = {}


# ============================================================
# CURRENT USER
# ============================================================

def get_current_user():

    mobile = session.get("mobile")

    if not mobile:
        return None

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT *
            FROM users
            WHERE mobile = ?
            """,
            (mobile,)
        )

        user = cursor.fetchone()

        if user is None:
            return None

        # Convert sqlite3.Row into normal Python dictionary
        return dict(user)

    finally:
        conn.close()


# ============================================================
# TEST EMAIL
# ============================================================

# ============================================================
# TEST EMAIL
# ============================================================

@app.route("/test-email")
def test_email():

    try:

        if not BREVO_SENDER_EMAIL:

            return (
                "BREVO_SENDER_EMAIL is not configured.",
                500
            )

        success = send_email(
            BREVO_SENDER_EMAIL,
            "E-DOC Email Test",
            "This is a test email from your E-DOC Flask application."
        )

        if success:

            return "Test email sent successfully!"

        return (
            "Email could not be sent.",
            500
        )

    except Exception as e:

        print(
            "EMAIL ERROR:",
            repr(e)
        )

        return (
            f"Email failed: {e}",
            500
        )


# ============================================================
# HOME
# ============================================================

@app.route("/")
def index():



    return redirect(
        url_for("login")
    )


# ============================================================
# LOGIN
# ============================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get(
            "email",
            ""
        ).strip().lower()

        password = request.form.get(
            "password",
            ""
        )

        if not email:
            flash(
                "Please enter your email address.",
                "error"
            )
            return redirect(
                url_for("login")
            )

        if not password:
            flash(
                "Please enter your password.",
                "error"
            )
            return redirect(
                url_for("login")
            )

        conn = get_connection()

        try:

            cursor = conn.cursor()

            cursor.execute(
                """
                SELECT *
                FROM users
                WHERE LOWER(email) = ?
                """,
                (email,)
            )

            user = cursor.fetchone()

        finally:
            conn.close()

        if not user:
            flash(
                "Email address is not registered.",
                "error"
            )
            return redirect(
                url_for("login")
            )

        stored_password = user["password"]

        if stored_password != password:
            flash(
                "Incorrect password.",
                "error"
            )
            return redirect(
                url_for("login")
            )

        # -----------------------------------------
        # LOGIN SESSION
        # -----------------------------------------

        session["user"] = {
            "id": user["id"],
            "email": user["email"],
            "mobile": user["mobile"]
        }

        # Keep this because the rest of your
        # application currently uses session["mobile"]
        session["mobile"] = user["mobile"]

        flash(
            "Login successful.",
            "success"
        )

        return redirect(
            url_for("dashboard")
        )

    return render_template(
        "login.html"
    )


# ============================================================
# LOGOUT
# ============================================================

@app.route("/logout")
def logout():

    session.clear()

    flash(
        "Logged out.",
        "info"
    )

    return redirect(url_for("login"))

def save_pending_signature(email, signature_data, step):
    """
    Save a signup signature on the server instead of
    putting the large Base64 data into the Flask session.
    """

    if not signature_data:
        return None

    email_hash = hashlib.sha256(
        email.lower().encode("utf-8")
    ).hexdigest()

    pending_dir = os.path.join(
        app.instance_path,
        "pending_signatures",
        email_hash
    )

    os.makedirs(
        pending_dir,
        exist_ok=True
    )

    # Remove data URL prefix if present
    if "," in signature_data:
        signature_data = signature_data.split(
            ",",
            1
        )[1]

    try:
        image_data = base64.b64decode(
            signature_data
        )
    except Exception:
        return None

    filename = f"signature_{step}.png"

    filepath = os.path.join(
        pending_dir,
        filename
    )

    with open(filepath, "wb") as file:
        file.write(image_data)

    return filepath


@app.route("/history")
def history():

    user = get_current_user()

    if not user:
        flash("Please login.", "error")
        return redirect(url_for("login"))

    conn = get_connection()

    try:

        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT
                application_no,
                applicant_name,
                file_type,
                request_date,
                status,
                remarks
            FROM requests
            WHERE user_mobile = ?
            ORDER BY request_date DESC
            """,
            (user["mobile"],)
        )

        requests_list = cursor.fetchall()

        print("=" * 60)
        print("HISTORY DEBUG")
        print("USER MOBILE:", user["mobile"])
        print("REQUEST COUNT:", len(requests_list))

        for row in requests_list:
            print(
                row["application_no"],
                row["file_type"],
                row["status"]
            )

        print("=" * 60)

    finally:
        conn.close()

    return render_template(
        "history.html",
        requests=requests_list
    )
# ============================================================
# SIGNUP - EMAIL
# ============================================================

@app.route("/signup/phone", methods=["GET", "POST"])
def signup_phone():

    if request.method == "POST":

        email = request.form.get(
            "email",
            ""
        ).strip().lower()

        if not email:

            flash(
                "Please enter email address.",
                "error"
            )

            return redirect(
                url_for("signup_phone")
            )

        email_pattern = (
            r"^[A-Za-z0-9._%+-]+"
            r"@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
        )

        if not re.fullmatch(
            email_pattern,
            email
        ):

            flash(
                "Please enter a valid email address.",
                "error"
            )

            return redirect(
                url_for("signup_phone")
            )

        # Generate 6-digit OTP
        otp = str(
            secrets.randbelow(900000) + 100000
        )

        session["signup"] = {

            "email": email,

            "email_otp": otp,

            "email_verified": False,

            "signatures": []
        }

        subject = (
            "E-Doc Authentication - "
            "Email Verification"
        )

        body = f"""
Dear User,

Your E-Doc Authentication verification OTP is:

{otp}

Please enter this OTP on the E-Doc Authentication portal to verify your email address.

This OTP is valid for this signup session only.

Please do not share this OTP with anyone.

Regards,
E-Doc Authentication
"""

        email_sent = send_email(
            email,
            subject,
            body
        )

        if not email_sent:

            session.pop(
                "signup",
                None
            )

            flash(
                "Unable to send OTP to this email address. Please try again.",
                "error"
            )

            return redirect(
                url_for("signup_phone")
            )

        flash(
            "A verification OTP has been sent to your email address.",
            "info"
        )

        return redirect(
            url_for("signup_phone_otp")
        )

    return render_template(
        "signup_phone.html"
    )


# ============================================================
# SIGNUP - EMAIL OTP
# ============================================================

@app.route(
    "/signup/phone/otp",
    methods=["GET", "POST"]
)
def signup_phone_otp():

    signup = session.get("signup")

    if not signup:

        flash(
            "Signup session expired. Start again.",
            "error"
        )

        return redirect(
            url_for("signup_phone")
        )

    if request.method == "POST":

        otp = request.form.get(
            "otp",
            ""
        ).strip()

        if otp == str(
            signup.get("email_otp", "")
        ):

            signup["email_verified"] = True

            session["signup"] = signup

            flash(
                "Email verified successfully.",
                "success"
            )

            return redirect(
                url_for("signup_password")
            )

        flash(
            "Wrong OTP. Please try again.",
            "error"
        )

        return redirect(
            url_for("signup_phone_otp")
        )

    return render_template(
        "signup_phone_otp.html",
        email=signup.get("email", "")
    )


# ============================================================
# SIGNUP - PASSWORD
# ============================================================

@app.route("/signup/password", methods=["GET", "POST"])
def signup_password():

    signup = session.get("signup")

    if not signup:
        flash("Please start signup again.", "error")
        return redirect(url_for("signup_phone"))

    if not signup.get("email_verified"):
        flash("Please verify your email first.", "error")
        return redirect(url_for("signup_phone"))

    if request.method == "POST":

        password = request.form.get("password", "")

        if len(password) < 4:
            flash(
                "Password must be at least 4 characters.",
                "error"
            )
            return redirect(url_for("signup_password"))

        signup["password"] = password

        session["signup"] = signup
        session.modified = True

        return redirect(url_for("signup_profile"))

    return render_template("signup_password.html")


# ============================================================
# SIGNUP - PROFILE
# ============================================================

@app.route("/signup/profile", methods=["GET", "POST"])
def signup_profile():

    signup = session.get("signup")

    if not signup:
        flash("Please start signup again.", "error")
        return redirect(url_for("signup_phone"))

    if not signup.get("email_verified"):
        flash("Please verify your email first.", "error")
        return redirect(url_for("signup_phone"))

    if "password" not in signup:
        flash("Please complete the password step first.", "error")
        return redirect(url_for("signup_password"))

    email = signup.get("email", "").strip().lower()

    if request.method == "POST":

        fullname = request.form.get("fullname", "").strip()
        gender = request.form.get("gender", "").strip()
        dob = request.form.get("dob", "").strip()
        occupation = request.form.get("occupation", "").strip()
        mobile_number = request.form.get("mobile_number", "").strip()
        address = request.form.get("address", "").strip()
        city = request.form.get("city", "").strip()
        state = request.form.get("state", "").strip()
        pincode = request.form.get("pincode", "").strip()

        # -------------------------
        # FULL NAME
        # -------------------------

        if not fullname:
            flash("Please enter your full name.", "error")
            return redirect(url_for("signup_profile"))

        if not re.fullmatch(r"[A-Za-z ]+", fullname):
            flash(
                "Full name should contain only letters and spaces.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # -------------------------
        # GENDER
        # -------------------------

        if gender not in ["Male", "Female", "Other"]:
            flash("Please select a valid gender.", "error")
            return redirect(url_for("signup_profile"))

        # -------------------------
        # DATE OF BIRTH
        # -------------------------

        if not dob:
            flash("Please enter your date of birth.", "error")
            return redirect(url_for("signup_profile"))

        try:
            dob_date = datetime.strptime(
                dob,
                "%Y-%m-%d"
            ).date()
        except ValueError:
            flash("Please enter a valid date of birth.", "error")
            return redirect(url_for("signup_profile"))

        today = date.today()
        minimum_dob = date(1950, 1, 1)

        if dob_date < minimum_dob:
            flash(
                "Date of birth must be between 1 January 1950 and today.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        if dob_date > today:
            flash(
                "Date of birth cannot be in the future.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        age = today.year - dob_date.year

        if (today.month, today.day) < (
            dob_date.month,
            dob_date.day
        ):
            age -= 1

        # -------------------------
        # EMAIL
        # -------------------------

        if not email:
            flash("Email address is missing.", "error")
            return redirect(url_for("signup_phone"))

        # -------------------------
        # MOBILE NUMBER
        # -------------------------

        if not mobile_number:
            flash("Please enter your mobile number.", "error")
            return redirect(url_for("signup_profile"))

        if not mobile_number.isdigit():
            flash(
                "Mobile number must contain only digits.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        if len(mobile_number) != 10:
            flash(
                "Mobile number must contain exactly 10 digits.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # -------------------------
        # OCCUPATION
        # -------------------------

        if occupation and len(occupation) > 50:
            flash(
                "Occupation cannot exceed 50 characters.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # -------------------------
        # ADDRESS
        # -------------------------

        if not address:
            flash(
                "Please enter your residential address.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        if len(address) > 250:
            flash(
                "Address cannot exceed 250 characters.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # -------------------------
        # CITY
        # -------------------------

        if city and not re.fullmatch(r"[A-Za-z ]+", city):
            flash(
                "City should contain only letters and spaces.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # -------------------------
        # STATE
        # -------------------------

        if state and not re.fullmatch(r"[A-Za-z ]+", state):
            flash(
                "State should contain only letters and spaces.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # -------------------------
        # PIN CODE
        # -------------------------

        if pincode:

            if not pincode.isdigit():
                flash(
                    "PIN Code must contain only digits.",
                    "error"
                )
                return redirect(url_for("signup_profile"))

            if len(pincode) != 6:
                flash(
                    "PIN Code must contain exactly 6 digits.",
                    "error"
                )
                return redirect(url_for("signup_profile"))

        # -------------------------
        # SAVE SIGNUP DATA
        # -------------------------

        signup["fullname"] = fullname
        signup["gender"] = gender
        signup["dob"] = dob
        signup["age"] = age
        signup["email"] = email
        signup["occupation"] = occupation
        signup["mobile_number"] = mobile_number
        signup["address"] = address
        signup["city"] = city
        signup["state"] = state
        signup["pincode"] = pincode

        if "signatures" not in signup:
            signup["signatures"] = []

        session["signup"] = signup
        session.modified = True

        return redirect(url_for("signup_pin"))

    return render_template(
        "signup_profile.html"
    )

# ============================================================
# SIGNUP - PIN
# ============================================================

@app.route("/signup/pin", methods=["GET", "POST"])
def signup_pin():

    signup = session.get("signup")

    if not signup:
        flash(
            "Please complete the signup process first.",
            "error"
        )
        return redirect(url_for("signup_phone"))

    if not signup.get("password"):
        flash(
            "Please complete the password step first.",
            "error"
        )
        return redirect(url_for("signup_password"))

    if request.method == "POST":

        pin = request.form.get("pin", "").strip()

        if len(pin) != 6 or not pin.isdigit():
            flash(
                "Transfer PIN must be 6 digits.",
                "error"
            )
            return redirect(url_for("signup_pin"))

        mobile_number = signup.get(
            "mobile_number",
            ""
        ).strip()

        if not mobile_number:
            flash(
                "Mobile number is missing.",
                "error"
            )
            return redirect(url_for("signup_profile"))

        # ------------------------------------------------
        # SAVE PIN IN SESSION
        # ------------------------------------------------

        signup["transfer_pin"] = pin

        session["signup"] = signup
        session.modified = True

        # ------------------------------------------------
        # CREATE USER BEFORE SIGNATURES
        # ------------------------------------------------

        conn = None

        try:

            conn = get_connection()
            cursor = conn.cursor()

            email = signup.get(
                "email",
                ""
            ).strip().lower()

            # --------------------------------------------
            # CHECK EMAIL
            # --------------------------------------------

            cursor.execute(
                """
                SELECT id
                FROM users
                WHERE LOWER(email) = ?
                """,
                (email,)
            )

            if cursor.fetchone():

                flash(
                    "An account with this email already exists.",
                    "error"
                )

                return redirect(
                    url_for("login")
                )

            # --------------------------------------------
            # CHECK MOBILE
            # --------------------------------------------

            cursor.execute(
                """
                SELECT id
                FROM users
                WHERE mobile = ?
                """,
                (mobile_number,)
            )

            if cursor.fetchone():

                flash(
                    "An account with this mobile number already exists.",
                    "error"
                )

                return redirect(
                    url_for("signup_profile")
                )

            # --------------------------------------------
            # INSERT USER
            # --------------------------------------------

            cursor.execute(
                """
                INSERT INTO users
                (
                    fullname,
                    gender,
                    dob,
                    age,
                    email,
                    occupation,
                    emergency_contact,
                    address,
                    city,
                    state,
                    pincode,
                    mobile,
                    password,
                    transfer_pin
                )
                VALUES
                (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?
                )
                """,
                (
                    signup.get("fullname", ""),
                    signup.get("gender", ""),
                    signup.get("dob", ""),
                    signup.get("age", 0),
                    email,
                    signup.get("occupation", ""),
                    signup.get("emergency_contact", ""),
                    signup.get("address", ""),
                    signup.get("city", ""),
                    signup.get("state", ""),
                    signup.get("pincode", ""),
                    mobile_number,
                    signup.get("password", ""),
                    pin
                )
            )

            conn.commit()

            print("=" * 60)
            print("USER CREATED")
            print("EMAIL:", email)
            print("MOBILE:", mobile_number)
            print("USER ID:", cursor.lastrowid)
            print("=" * 60)

        except sqlite3.IntegrityError as e:

            if conn:
                conn.rollback()

            print("USER CREATION INTEGRITY ERROR:", repr(e))

            flash(
                "This email or mobile number is already registered.",
                "error"
            )

            return redirect(
                url_for("signup_profile")
            )

        except Exception as e:

            if conn:
                conn.rollback()

            print("=" * 60)
            print("USER CREATION ERROR:", repr(e))
            print("=" * 60)

            flash(
                "Unable to create account. Please try again.",
                "error"
            )

            return redirect(
                url_for("signup_pin")
            )

        finally:

            if conn:
                conn.close()

        # ------------------------------------------------
        # GO TO FIRST SIGNATURE
        # ------------------------------------------------

        return redirect(
            url_for(
                "signup_signature",
                step=1
            )
        )

    return render_template(
        "signup_pin.html"
    )
# ============================================================
# SIGNUP - SIGNATURES
# ============================================================

@app.route(
    "/signup/signature/<int:step>",
    methods=["GET", "POST"]
)
def signup_signature(step):

    # ----------------------------------------------------
    # CHECK STEP
    # ----------------------------------------------------

    if step not in (1, 2, 3):

        flash(
            "Invalid signature step.",
            "error"
        )

        return redirect(
            url_for("signup_pin")
        )


    # ----------------------------------------------------
    # GET SIGNUP DATA
    # ----------------------------------------------------

    signup = session.get("signup")

    if not signup:

        flash(
            "Signup session expired. Please start again.",
            "error"
        )

        return redirect(
            url_for("signup_phone")
        )


    # ----------------------------------------------------
    # CHECK TRANSFER PIN
    # ----------------------------------------------------

    if not signup.get("transfer_pin"):

        flash(
            "Please set your transfer PIN first.",
            "error"
        )

        return redirect(
            url_for("signup_pin")
        )


    # ----------------------------------------------------
    # CHECK MOBILE
    # ----------------------------------------------------

    mobile_number = signup.get(
        "mobile_number",
        ""
    ).strip()

    if not mobile_number:

        flash(
            "Mobile number is missing.",
            "error"
        )

        return redirect(
            url_for("signup_profile")
        )


    # ----------------------------------------------------
    # POST
    # ----------------------------------------------------

    if request.method == "POST":

        sig_data = request.form.get(
            "signature_data",
            ""
        ).strip()


        print("=" * 60)
        print("SIGNATURE ROUTE")
        print("STEP:", step)
        print("MOBILE:", mobile_number)
        print("SIGNATURE RECEIVED:", bool(sig_data))
        print("SIGNATURE LENGTH:", len(sig_data))
        print("=" * 60)


        # ------------------------------------------------
        # CHECK SIGNATURE
        # ------------------------------------------------

        if not sig_data:

            flash(
                "Signature was not received. Please draw your signature again.",
                "error"
            )

            return redirect(
                url_for(
                    "signup_signature",
                    step=step
                )
            )


        conn = None

        try:

            conn = get_connection()

            cursor = conn.cursor()


            # --------------------------------------------
            # COUNT EXISTING SIGNATURES
            # --------------------------------------------

            cursor.execute(
                """
                SELECT COUNT(*) AS total
                FROM signatures
                WHERE user_mobile = ?
                """,
                (mobile_number,)
            )

            result = cursor.fetchone()

            existing_count = result["total"]


            print(
                "EXISTING SIGNATURES:",
                existing_count
            )


            # --------------------------------------------
            # PREVENT MORE THAN 3
            # --------------------------------------------

            if existing_count >= 3:

                session.pop(
                    "signup",
                    None
                )

                flash(
                    "All three signatures are already saved.",
                    "success"
                )

                return redirect(
                    url_for("login")
                )


            # --------------------------------------------
            # SAVE SIGNATURE
            # --------------------------------------------

            cursor.execute(
                """
                INSERT INTO signatures
                (
                    user_mobile,
                    signature
                )
                VALUES (?, ?)
                """,
                (
                    mobile_number,
                    sig_data
                )
                
            )


            conn.commit()


            print(
                "SIGNATURE SAVED SUCCESSFULLY:",
                existing_count + 1
            )


        except Exception as e:

            if conn:
                conn.rollback()

            print("=" * 60)
            print("SIGNATURE DATABASE ERROR")
            print(repr(e))
            print("=" * 60)


            flash(
                "Unable to save signature. Please try again.",
                "error"
            )

            return redirect(
                url_for(
                    "signup_signature",
                    step=step
                )
            )


        finally:

            if conn:
                conn.close()


        # ------------------------------------------------
        # NEXT SIGNATURE
        # ------------------------------------------------

        if step == 1:

            return redirect(
                url_for(
                    "signup_signature",
                    step=2
                )
            )


        if step == 2:

            return redirect(
                url_for(
                    "signup_signature",
                    step=3
                )
            )


        # ------------------------------------------------
        # SIGNATURE 3
        # ------------------------------------------------

        if step == 3:

            conn = None

            try:

                conn = get_connection()

                cursor = conn.cursor()

                cursor.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM signatures
                    WHERE user_mobile = ?
                    """,
                    (mobile_number,)
                )

                result = cursor.fetchone()

                total_signatures = result["total"]


                print(
                    "FINAL SIGNATURE COUNT:",
                    total_signatures
                )


                if total_signatures != 3:

                    flash(
                        "All three signatures were not saved.",
                        "error"
                    )

                    return redirect(
                        url_for(
                            "signup_signature",
                            step=step
                        )
                    )


            finally:

                if conn:
                    conn.close()


            # --------------------------------------------
            # ACCOUNT CREATED
            # --------------------------------------------

            session.pop(
                "signup",
                None
            )

            flash(
                "Account created successfully. Please login.",
                "success"
            )

            return redirect(
                url_for("login")
            )


    # ----------------------------------------------------
    # GET
    # ----------------------------------------------------

    return render_template(
        "signup_signature.html",
        step=step
    )

# ============================================================
# DASHBOARD
# ============================================================

@app.route("/dashboard")
def dashboard():

    user = get_current_user()

    if not user:
        flash("Please login.", "error")
        return redirect(url_for("login"))
    ensure_user_history_support()
    conn = get_connection()

    try:
        cursor = conn.cursor()

        # -----------------------------------------
        # TOTAL REQUESTS
        # -----------------------------------------

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM requests
            WHERE user_mobile = ?
            """,
            (user["mobile"],)
        )

        total_requests = cursor.fetchone()["total"]


        # -----------------------------------------
        # PENDING REQUESTS
        # -----------------------------------------

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM requests
            WHERE user_mobile = ?
            AND LOWER(status) = 'pending'
            """,
            (user["mobile"],)
        )

        pending_requests = cursor.fetchone()["total"]


        # -----------------------------------------
        # APPROVED REQUESTS
        # -----------------------------------------

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM requests
            WHERE user_mobile = ?
            AND LOWER(status) = 'approved'
            """,
            (user["mobile"],)
        )

        approved_requests = cursor.fetchone()["total"]


        # -----------------------------------------
        # DENIED REQUESTS
        # -----------------------------------------

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM requests
            WHERE user_mobile = ?
            AND LOWER(status) = 'denied'
            """,
            (user["mobile"],)
        )

        denied_requests = cursor.fetchone()["total"]
# ==========================================================
# NEW DEPARTMENT RESPONSES
# ==========================================================

        cursor.execute(
            """
            SELECT COUNT(*) AS total
            FROM requests
            WHERE user_mobile = ?
            AND LOWER(COALESCE(status, ''))
            IN ('approved', 'denied')
            AND COALESCE(response_seen, 0) = 0
            """,
            (user["mobile"],)
        )

        unread_responses = cursor.fetchone()["total"]

        # -----------------------------------------
        # DEBUG
        # -----------------------------------------

        print("=" * 60)
        print("DASHBOARD REQUEST COUNTS")
        print("USER MOBILE:", user["mobile"])
        print("TOTAL:", total_requests)
        print("PENDING:", pending_requests)
        print("APPROVED:", approved_requests)
        print("DENIED:", denied_requests)
        print("=" * 60)


    finally:
        conn.close()


    return render_template(
        "dashboard.html",
        user=user,
        total_requests=total_requests,
        pending_requests=pending_requests,
        approved_requests=approved_requests,
        denied_requests=denied_requests
    )

# ============================================================
# VEHICLE FORM
# ============================================================

@app.route(
    "/file/vehicle",
    methods=["GET", "POST"]
)
def file_vehicle():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    if request.method == "POST":

        owner_name = request.form.get(
            "owner_name",
            ""
        ).strip()

        reg_number = request.form.get(
            "reg_number",
            ""
        ).strip()

        buyer_name = request.form.get(
            "buyer_name",
            ""
        ).strip()

        vehicle_photo = request.files.get(
            "vehicle_photo"
        )

        rc_book = request.files.get(
            "rc_book"
        )

        insurance = request.files.get(
            "insurance"
        )

        pollution_certificate = request.files.get(
            "pollution_certificate"
        )

        owner_aadhaar = request.files.get(
            "owner_aadhaar"
        )

        buyer_aadhaar = request.files.get(
            "buyer_aadhaar"
        )

        required_files = {
            "Vehicle Photo": vehicle_photo,
            "RC Book": rc_book,
            "Insurance": insurance,
            "Pollution Certificate": pollution_certificate,
            "Owner Aadhaar": owner_aadhaar,
            "Buyer Aadhaar": buyer_aadhaar
        }

        for label, file in required_files.items():

            if file is None or not file.filename:

                flash(
                    f"Please upload {label}.",
                    "error"
                )

                return redirect(
                    url_for("file_vehicle")
                )

        vehicle_folder = os.path.join(
            "uploads",
            "vehicles"
        )

        os.makedirs(
            vehicle_folder,
            exist_ok=True
        )

        vehicle_photo_name = (
            str(uuid.uuid4())
            + "_"
            + vehicle_photo.filename
        )

        rc_book_name = (
            str(uuid.uuid4())
            + "_"
            + rc_book.filename
        )

        insurance_name = (
            str(uuid.uuid4())
            + "_"
            + insurance.filename
        )

        pollution_name = (
            str(uuid.uuid4())
            + "_"
            + pollution_certificate.filename
        )

        owner_aadhaar_name = (
            str(uuid.uuid4())
            + "_"
            + owner_aadhaar.filename
        )

        buyer_aadhaar_name = (
            str(uuid.uuid4())
            + "_"
            + buyer_aadhaar.filename
        )

        vehicle_photo.save(
            os.path.join(
                vehicle_folder,
                vehicle_photo_name
            )
        )

        rc_book.save(
            os.path.join(
                vehicle_folder,
                rc_book_name
            )
        )

        insurance.save(
            os.path.join(
                vehicle_folder,
                insurance_name
            )
        )

        pollution_certificate.save(
            os.path.join(
                vehicle_folder,
                pollution_name
            )
        )

        owner_aadhaar.save(
            os.path.join(
                vehicle_folder,
                owner_aadhaar_name
            )
        )

        buyer_aadhaar.save(
            os.path.join(
                vehicle_folder,
                buyer_aadhaar_name
            )
        )

        details = (
            f"Vehicle Transfer: "
            f"Owner={owner_name}, "
            f"RegNo={reg_number}, "
            f"Buyer={buyer_name}"
        )

        session["current_doc"] = {

            "file_type": "vehicle",

            "details": details,

            "vehicle_photo": vehicle_photo_name,

            "rc_book": rc_book_name,

            "insurance": insurance_name,

            "pollution_certificate": pollution_name,

            "owner_aadhaar": owner_aadhaar_name,

            "buyer_aadhaar": buyer_aadhaar_name
        }

        return redirect(
            url_for("enter_pin")
        )

    return render_template(
        "vehicle_form.html"
    )


# ============================================================
# PROPERTY FORM
# ============================================================

@app.route(
    "/file/property",
    methods=["GET", "POST"]
)
def file_property():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    if request.method == "POST":

        owner_name = request.form.get(
            "owner_name",
            ""
        ).strip()

        property_id = request.form.get(
            "property_id",
            ""
        ).strip()

        survey_no = request.form.get(
            "survey_no",
            ""
        ).strip()

        property_type = request.form.get(
            "property_type",
            ""
        ).strip()

        property_address = request.form.get(
            "property_address",
            ""
        ).strip()

        to_name = request.form.get(
            "to_name",
            ""
        ).strip()

        details = f"""
Property Transfer

Current Owner : {owner_name}

Property ID : {property_id}

Survey No : {survey_no}

Property Type : {property_type}

Address : {property_address}

Transfer To : {to_name}
"""

        session["current_doc"] = {

            "file_type": "property",

            "details": details
        }

        return redirect(
            url_for("enter_pin")
        )

    return render_template(
        "property_form.html"
    )


# ============================================================
# USER VIDEO
# ============================================================

@app.route(
    "/user/video/<int:request_id>"
)
def user_video(request_id):

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE id = ?
        """,
        (request_id,)
    )

    db_request = cursor.fetchone()

    conn.close()

    if db_request is None:

        flash(
            "Application not found.",
            "error"
        )

        return redirect(
            url_for("dashboard")
        )

    return render_template(
        "user_video.html",
        request=db_request
    )

# ============================================================
# TRANSFER DOCUMENT SELECTION
# ============================================================

@app.route("/transfer")
def transfer():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    return render_template(
        "transfer.html"
    )
# ============================================================
# ENTER TRANSFER PIN
# ============================================================

@app.route(
    "/enter-pin",
    methods=["GET", "POST"]
)
def enter_pin():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    if "current_doc" not in session:

        flash(
    "Please select a document transfer type first.",
    "error"
)

        return redirect(
            url_for("dashboard")
        )

    if request.method == "POST":

        pin = request.form.get(
            "pin",
            ""
        ).strip()

        if pin == user["transfer_pin"]:

            return redirect(
                url_for("sign_document")
            )

        flash(
            "Wrong transfer PIN. Try again or use Forgot PIN flow (not yet added).",
            "error"
        )

        return redirect(
            url_for("enter_pin")
        )

    return render_template(
        "enter_pin.html"
    )


# ============================================================
# SIGN DOCUMENT
# ============================================================

# ============================================================
# SIGN DOCUMENT
# ============================================================

@app.route(
    "/sign-document",
    methods=["GET", "POST"]
)
def sign_document():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    current_doc = session.get(
        "current_doc"
    )

    if not current_doc:

        flash(
            "No document in progress.",
            "error"
        )

        return redirect(
            url_for("dashboard")
        )

    # ========================================================
    # POST - VERIFY SIGNATURE
    # ========================================================

    if request.method == "POST":

        sig_data = request.form.get(
            "signature_data",
            ""
        ).strip()

        if not sig_data:

            flash(
                "Please draw your signature.",
                "error"
            )

            return redirect(
                url_for("sign_document")
            )

        # ----------------------------------------------------
        # DATABASE CONNECTION
        # ----------------------------------------------------

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT signature
            FROM signatures
            WHERE user_mobile = ?
            """,
            (user["mobile"],)
        )

        registered_signatures = cursor.fetchall()

        # ----------------------------------------------------
        # DEBUG INFORMATION
        # ----------------------------------------------------

        print("================================")
        print("SIGNATURE DEBUG")
        print("USER MOBILE:", user["mobile"])
        print(
            "REGISTERED SIGNATURES:",
            len(registered_signatures)
        )
        print(
            "NEW SIGNATURE EXISTS:",
            bool(sig_data)
        )
        print(
            "NEW SIGNATURE LENGTH:",
            len(sig_data)
        )
        print("================================")

        for i, row in enumerate(
            registered_signatures
        ):

            stored_sig = row["signature"]

            print(
                f"STORED SIGNATURE {i + 1}:",
                "EXISTS" if stored_sig else "EMPTY"
            )

            print(
                f"STORED SIGNATURE {i + 1} LENGTH:",
                len(stored_sig)
                if stored_sig
                else 0
            )

        print("================================")

        # ----------------------------------------------------
        # SIGNATURE COMPARISON
        # ----------------------------------------------------

        best_score = 0
        best_stored_signature = None

        for i, row in enumerate(
            registered_signatures
        ):

            stored_sig = row["signature"]

            print(
                "Checking registered signature:",
                i + 1
            )

            print(
                "Stored signature length:",
                len(stored_sig)
                if stored_sig
                else 0
            )

            if not stored_sig:
                continue

            try:

                score = compare_signatures(
                    stored_sig,
                    sig_data
                )

                print(
                    "Score:",
                    score
                )

                if score > best_score:
                    best_score = score
                    best_stored_signature = stored_sig

            except Exception as e:

                print(
                    "SIGNATURE COMPARISON ERROR:",
                    repr(e)
                )

        # ----------------------------------------------------
        # FINAL SCORE
        # ----------------------------------------------------

        print(
            "BEST SCORE:",
            best_score
        )

        # ----------------------------------------------------
        # SIGNATURE FAILED
        # ----------------------------------------------------

        if best_score < 50:

            conn.close()

            flash(
                (
                    "Signature verification failed! "
                    f"Match = {best_score:.2f}%"
                ),
                "error"
            )

            return redirect(
                url_for("sign_document")
            )

        # ----------------------------------------------------
        # SIGNATURE SUCCESSFUL
        # ----------------------------------------------------

        application_no = (
            "APP"
            + str(int(time.time()))
        )

        cursor.execute(
    """
    INSERT INTO requests
    (
        application_no,
        user_mobile,
        applicant_name,
        file_type,
        details,
        stored_signature,
        verification_signature,
        vehicle_photo,
        rc_book,
        insurance,
        pollution_certificate,
        owner_aadhaar,
        buyer_aadhaar,
        status
    )
    VALUES
    (
        ?, ?, ?, ?, ?, ?, ?, ?,
        ?, ?, ?, ?, ?, ?
    )
    """,
    (
        application_no,
        user["mobile"],
        user["fullname"],
        current_doc["file_type"],
        current_doc["details"],

        registered_signatures[0]["signature"],
        sig_data,

        current_doc.get(
            "vehicle_photo"
        ),
        current_doc.get(
            "rc_book"
        ),
        current_doc.get(
            "insurance"
        ),
        current_doc.get(
            "pollution_certificate"
        ),
        current_doc.get(
            "owner_aadhaar"
        ),
        current_doc.get(
            "buyer_aadhaar"
        ),
        "Pending"
    )
)

        conn.commit()
        conn.close()

        # ----------------------------------------------------
        # CLEAR CURRENT DOCUMENT
        # ----------------------------------------------------

        session.pop(
            "current_doc",
            None
        )

        flash(
            "Signature verified successfully!",
            "success"
        )

        return redirect(
            url_for("dashboard")
        )

    # ========================================================
    # GET - SHOW SIGNATURE PAGE
    # ========================================================

    return render_template(
        "sign_document.html"
    )


# ============================================================
# RESULT SUCCESS
# ============================================================

@app.route("/result/success")
def result_success():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    doc_id = session.get(
        "last_doc_id"
    )

    if not doc_id:

        return redirect(
            url_for("dashboard")
        )

    return render_template(
        "result_success.html",
        doc_id=doc_id
    )


# ============================================================
# RESULT FAILURE
# ============================================================

@app.route("/result/failure")
def result_failure():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    return render_template(
        "result_failure.html"
    )


# ============================================================
# DOWNLOAD DOCUMENT
# ============================================================

@app.route(
    "/download/<int:doc_id>"
)
def download_document(doc_id):

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE id = ?
        AND user_mobile = ?
        """,
        (
            doc_id,
            session["mobile"]
        )
    )

    doc = cursor.fetchone()

    conn.close()

    if not doc:

        flash(
            "Document not found.",
            "error"
        )

        return redirect(
            url_for("dashboard")
        )

    content = (
        "E-Doc Transfer Copy\n\n"
        f"Type: {doc['file_type']}\n"
        f"Status: {doc['status']}\n"
        f"Details: {doc['details']}\n"
    )

    response = make_response(
        content
    )

    response.headers[
        "Content-Type"
    ] = "text/plain"

    response.headers[
        "Content-Disposition"
    ] = (
        f"attachment; "
        f"filename=transfer_{doc_id}.txt"
    )

    return response


# ============================================================
# DEPARTMENT LOGIN
# ============================================================

@app.route(
    "/department/login",
    methods=["GET", "POST"]
)
def department_login():

    if request.method == "POST":

        name = request.form.get(
            "name",
            ""
        ).strip()

        dept_id = request.form.get(
            "dept_id",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        ).strip()

        if not dept_id:

            flash(
                "Department ID is required.",
                "error"
            )

            return redirect(
                url_for("department_login")
            )

        if dept_id in departments:

            officer = departments[
                dept_id
            ]

            if officer["password"] == password:

                session[
                    "department"
                ] = dept_id

                flash(
                    "Login Successful",
                    "success"
                )

                return redirect(
                    url_for(
                        "department_dashboard"
                    )
                )

            flash(
                "Wrong Password",
                "error"
            )

            return redirect(
                url_for(
                    "department_login"
                )
            )

        departments[dept_id] = {

            "name": name,

            "password": password,

            "approved": [],

            "denied": []
        }

        session[
            "department"
        ] = dept_id

        flash(
            "Department Account Created Successfully",
            "success"
        )

        return redirect(
            url_for(
                "department_dashboard"
            )
        )

    return render_template(
        "department/login.html"
    )

@app.route("/department/logout")
def department_logout():

    session.pop("department_user", None)

    flash("You have been logged out.", "success")

    return redirect(url_for("department_login"))
@app.route("/history")
def user_history():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    ensure_user_history_support()

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT
                id,
                application_no,
                applicant_name,
                file_type,
                request_date,
                status,
                remarks,
                response_seen,
                response_updated_at

            FROM requests

            WHERE user_mobile = ?

            ORDER BY
                request_date DESC,
                id DESC
            """,
            (user["mobile"],)
        )

        history_requests = cursor.fetchall()


        # Mark department responses as read.
        # The rows already fetched above still show NEW
        # during this visit. On the next visit, NEW disappears.
        cursor.execute(
            """
            UPDATE requests

            SET response_seen = 1

            WHERE user_mobile = ?

            AND LOWER(COALESCE(status, ''))
                IN ('approved', 'denied')

            AND COALESCE(response_seen, 0) = 0
            """,
            (user["mobile"],)
        )

        conn.commit()

    finally:
        conn.close()


    return render_template(
        "history.html",
        user=user,
        requests=history_requests
    )
# ============================================================
# DEPARTMENT DASHBOARD
# ============================================================

@app.route(
    "/department/dashboard"
)
def department_dashboard():

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT COUNT(*)
        FROM requests
        WHERE status = 'Pending'
        """
    )

    pending = cursor.fetchone()[0]

    cursor.execute(
        """
        SELECT COUNT(*)
        FROM requests
        WHERE status = 'Approved'
        """
    )

    approved = cursor.fetchone()[0]

    cursor.execute(
        """
        SELECT COUNT(*)
        FROM requests
        WHERE status = 'Denied'
        """
    )

    denied = cursor.fetchone()[0]

    conn.close()

    return render_template(
        "department/dashboard.html",
        pending=pending,
        approved=approved,
        denied=denied
    )


# ============================================================
# DEPARTMENT REQUESTS
# ============================================================

@app.route(
    "/department/request"
)
def department_request():

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE status = 'Pending'
        ORDER BY id DESC
        """
    )

    requests_list = cursor.fetchall()

    conn.close()

    return render_template(
        "department/request_files.html",
        requests=requests_list
    )


# ============================================================
# DEPARTMENT SIGNATURE
# ============================================================

@app.route(
    "/department/signature/<int:request_id>"
)
def department_signature(request_id):

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE id = ?
        """,
        (request_id,)
    )

    db_request = cursor.fetchone()

    conn.close()

    if db_request is None:

        flash(
            "Request not found.",
            "error"
        )

        return redirect(
            url_for(
                "department_request"
            )
        )

    return render_template(
        "department/signature_verification.html",
        request=db_request
    )


# ============================================================
# DEPARTMENT SIGNATURE ACCEPT
# ============================================================

@app.route(
    "/department/signature_accept/<int:request_id>",
    methods=["POST"]
)
def signature_accept(request_id):

    ensure_user_history_support()

    remarks = request.form.get(
        "remarks",
        ""
    ).strip()

    if not remarks:

        remarks = (
            "Documents submitted for verification."
        )

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        UPDATE requests
        SET remarks = ?
        WHERE id = ?
        """,
        (
            remarks,
            request_id
        )
    )

    conn.commit()
    conn.close()

    return redirect(
        url_for(
            "department_video",
            request_id=request_id
        )
    )


# ============================================================
# DEPARTMENT SIGNATURE REJECT
# ============================================================

@app.route(
    "/department/signature_reject/<int:request_id>",
    methods=["POST"]
)
def signature_reject(request_id):

    ensure_user_history_support()

    remarks = request.form.get(
        "remarks",
        ""
    ).strip()

    if not remarks:

        remarks = (
            "Application rejected by department."
        )

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        UPDATE requests
        SET status = 'Denied',
            remarks = ?
        WHERE id = ?
        """,
        (
            remarks,
            request_id
        )
    )

    conn.commit()
    conn.close()

    flash(
        "Application Rejected.",
        "error"
    )

    return redirect(
        url_for(
            "department_dashboard"
        )
    )


# ============================================================
# DEPARTMENT VIDEO VERIFICATION
# ============================================================

@app.route(
    "/department/video/<int:request_id>",
    methods=["GET", "POST"]
)
def department_video(request_id):

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE id = ?
        """,
        (request_id,)
    )

    db_request = cursor.fetchone()

    if db_request is None:

        conn.close()

        flash(
            "Request not found.",
            "error"
        )

        return redirect(
            url_for(
                "department_request"
            )
        )

    if request.method == "POST":

        action = request.form.get(
            "action",
            ""
        )

        remarks = request.form.get(
            "remarks",
            ""
        ).strip()

        if not remarks:

            conn.close()

            flash(
                "Please enter officer remarks before completing verification.",
                "error"
            )

            return redirect(
                url_for(
                    "department_video",
                    request_id=request_id
                )
            )

        if action == "accept":

            cursor.execute(
                """
                UPDATE requests
                SET status = 'Approved',
                    remarks = ?
                WHERE id = ?
                """,
                (
                    remarks,
                    request_id
                )
            )

            cursor.execute(
                """
                INSERT INTO notifications
                (
                    user_mobile,
                    message
                )
                VALUES (?, ?)
                """,
                (
                    db_request["user_mobile"],
                    "Your application has been APPROVED."
                )
            )

        elif action == "reject":

            cursor.execute(
                """
                UPDATE requests
                SET status = 'Denied',
                    remarks = ?
                WHERE id = ?
                """,
                (
                    remarks,
                    request_id
                )
            )

            cursor.execute(
                """
                INSERT INTO notifications
                (
                    user_mobile,
                    message
                )
                VALUES (?, ?)
                """,
                (
                    db_request["user_mobile"],
                    "Your application has been REJECTED."
                )
            )

        else:

            conn.close()

            flash(
                "Invalid verification action.",
                "error"
            )

            return redirect(
                url_for(
                    "department_video",
                    request_id=request_id
                )
            )

        conn.commit()
        conn.close()

        flash(
            "Verification completed successfully.",
            "success"
        )

        return redirect(
            url_for(
                "department_dashboard"
            )
        )

    conn.close()

    return render_template(
        "department/video_verification.html",
        request=db_request
    )


# ============================================================
# NOTIFICATIONS
# ============================================================

@app.route("/notifications")
def notifications():

    user = get_current_user()

    if not user:

        flash(
            "Please login.",
            "error"
        )

        return redirect(
            url_for("login")
        )

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM notifications
        WHERE user_mobile = ?
        ORDER BY id DESC
        """,
        (session["mobile"],)
    )

    messages = cursor.fetchall()

    conn.close()

    return render_template(
        "notifications.html",
        messages=messages
    )


# ============================================================
# APPROVED FILES
# ============================================================

@app.route(
    "/department/approved"
)
def approved_files():

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE status = 'Approved'
        ORDER BY id DESC
        """
    )

    requests_list = cursor.fetchall()

    conn.close()

    return render_template(
        "department/approved_files.html",
        requests=requests_list
    )


# ============================================================
# DENIED FILES
# ============================================================

@app.route(
    "/department/denied"
)
def denied_files():

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT *
        FROM requests
        WHERE status = 'Denied'
        ORDER BY id DESC
        """
    )

    requests_list = cursor.fetchall()

    conn.close()

    return render_template(
        "department/denied_files.html",
        requests=requests_list
    )


# ============================================================
# UPLOADED FILES
# ============================================================

@app.route(
    "/uploads/<folder>/<filename>"
)
def uploaded_file(folder, filename):

    return send_from_directory(
        os.path.join(
            app.config["UPLOAD_FOLDER"],
            folder
        ),
        filename
    )
@app.route("/department/create-password", methods=["GET", "POST"])
def department_create_password():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        dept_id = request.form.get("dept_id", "").strip()
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()

        if not name or not dept_id or not password or not confirm_password:
            flash("Please fill in all fields.", "error")
            return redirect(url_for("department_create_password"))

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("department_create_password"))

        # Continue with your database update here

        flash("Password created successfully. You can now login.", "success")
        return redirect(url_for("department_login"))

    return render_template("department/create_password.html")

# ============================================================
# RUN
# ============================================================

if __name__ == "__main__":

    app.run(
        debug=True
    )
