"""
MakeMyTrip - Travel, Transport, Payment & Insurance Application
CSC203B Software Development Fundamentals Assignment
"""

import os
import random
import sqlite3
import uuid
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from catalog import DESTINATIONS, INSURANCE_PLANS, PROMO_CODES, TRANSPORT_OPTIONS

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "mmt-sdf-csc203b-secret-2026")
DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "makemytrip.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email_or_phone TEXT UNIQUE NOT NULL,
            auth_provider TEXT DEFAULT 'Direct OTP',
            kyc_status TEXT DEFAULT 'Pending',
            kyc_doc_type TEXT,
            kyc_doc_number TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transport_inventory (
            option_id TEXT PRIMARY KEY,
            from_city TEXT NOT NULL,
            to_city TEXT NOT NULL,
            transport_type TEXT NOT NULL,
            operator TEXT NOT NULL,
            departure TEXT NOT NULL,
            arrival TEXT NOT NULL,
            duration TEXT NOT NULL,
            fare REAL NOT NULL,
            seats_available INTEGER NOT NULL,
            class_type TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS bookings (
            booking_id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            option_id TEXT NOT NULL,
            from_city TEXT NOT NULL,
            to_city TEXT NOT NULL,
            transport_type TEXT NOT NULL,
            operator TEXT NOT NULL,
            travel_date TEXT NOT NULL,
            passengers INTEGER NOT NULL,
            base_fare REAL NOT NULL,
            insurance_code TEXT,
            insurance_premium REAL DEFAULT 0,
            discount_amount REAL DEFAULT 0,
            total_amount REAL NOT NULL,
            booking_status TEXT NOT NULL,
            confirmation_ref TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        );

        CREATE TABLE IF NOT EXISTS payments (
            payment_id TEXT PRIMARY KEY,
            booking_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            method TEXT NOT NULL,
            payment_status TEXT NOT NULL,
            transaction_ref TEXT NOT NULL,
            paid_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS insurance_policies (
            policy_id TEXT PRIMARY KEY,
            booking_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            policy_code TEXT NOT NULL,
            plan_name TEXT NOT NULL,
            coverage_amount TEXT NOT NULL,
            policy_status TEXT NOT NULL,
            issued_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS insurance_claims (
            claim_id TEXT PRIMARY KEY,
            policy_id TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            emergency_type TEXT NOT NULL,
            emergency_details TEXT NOT NULL,
            claim_status TEXT NOT NULL,
            submitted_at TEXT NOT NULL
        );
        """
    )

    for opt in TRANSPORT_OPTIONS:
        db.execute(
            """
            INSERT OR IGNORE INTO transport_inventory
            (option_id, from_city, to_city, transport_type, operator, departure, arrival, duration, fare, seats_available, class_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                opt["option_id"],
                opt["from_city"],
                opt["to_city"],
                opt["transport_type"],
                opt["operator"],
                opt["departure"],
                opt["arrival"],
                opt["duration"],
                opt["fare"],
                opt["seats_available"],
                opt["class_type"],
            ),
        )
    db.commit()
    db.close()


init_db()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue with your booking.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def current_user():
    if "user_id" not in session:
        return None
    db = get_db()
    return db.execute(
        "SELECT * FROM users WHERE user_id = ?", (session["user_id"],)
    ).fetchone()


@app.context_processor
def inject_user():
    return {"user": current_user()}


# ------------------------------------------------------------------------------
# FR-02: Dashboard & Destination Discovery
# ------------------------------------------------------------------------------
@app.route("/")
def index():
    q = request.args.get("q", "").strip().lower()
    destinations = DESTINATIONS
    if q:
        destinations = [
            d
            for d in DESTINATIONS
            if q in d["from_city"].lower()
            or q in d["to_city"].lower()
            or q in d["tagline"].lower()
        ]
    cities = sorted(
        list({d["from_city"] for d in DESTINATIONS} | {d["to_city"] for d in DESTINATIONS})
    )
    return render_template(
        "index.html", destinations=destinations, cities=cities, query=request.args.get("q", "")
    )


# ------------------------------------------------------------------------------
# FR-01: User Authentication (Email/Phone OTP + Third-Party Provider)
# ------------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        provider = request.form.get("provider", "Direct OTP").strip()
        full_name = request.form.get("full_name", "").strip() or "Shrinidhi S K"
        contact = request.form.get("email_or_phone", "").strip()

        if provider != "Direct OTP" and not contact:
            contact = f"traveller.{provider.lower()}@makemytrip-demo.in"

        if not contact:
            flash("Please enter a valid email address or mobile number.", "danger")
            return redirect(url_for("login"))

        otp = str(random.randint(100000, 999999))
        session["pending_auth"] = {
            "full_name": full_name,
            "contact": contact,
            "provider": provider,
            "otp": otp,
        }
        flash(f"Verification OTP generated for {contact}.", "info")
        return redirect(url_for("verify_otp"))

    return render_template("login.html")


@app.route("/verify-otp", methods=["GET", "POST"])
def verify_otp():
    pending = session.get("pending_auth")
    if not pending:
        return redirect(url_for("login"))

    if request.method == "POST":
        entered_otp = request.form.get("otp", "").strip()
        if entered_otp != pending["otp"]:
            flash("Invalid verification OTP. Please check the code and retry.", "danger")
            return render_template("verify_otp.html", pending=pending)

        db = get_db()
        existing = db.execute(
            "SELECT * FROM users WHERE email_or_phone = ?", (pending["contact"],)
        ).fetchone()
        if existing:
            user_id = existing["user_id"]
        else:
            cur = db.execute(
                """
                INSERT INTO users (full_name, email_or_phone, auth_provider, kyc_status, created_at)
                VALUES (?, ?, ?, 'Pending', ?)
                """,
                (
                    pending["full_name"],
                    pending["contact"],
                    pending["provider"],
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                ),
            )
            db.commit()
            user_id = cur.lastrowid

        session.pop("pending_auth", None)
        session["user_id"] = user_id
        flash("Authentication successful! Welcome to MakeMyTrip.", "success")
        return redirect(url_for("index"))

    return render_template("verify_otp.html", pending=pending)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out securely.", "info")
    return redirect(url_for("index"))


# ------------------------------------------------------------------------------
# FR-07: KYC Verification & Profile Management
# ------------------------------------------------------------------------------
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    user = current_user()
    if request.method == "POST":
        doc_type = request.form.get("kyc_doc_type", "").strip()
        doc_number = request.form.get("kyc_doc_number", "").strip()
        if not doc_type or len(doc_number) < 6:
            flash("Please provide a valid identity document type and number.", "danger")
        else:
            db.execute(
                """
                UPDATE users
                SET kyc_status = 'Verified', kyc_doc_type = ?, kyc_doc_number = ?
                WHERE user_id = ?
                """,
                (doc_type, doc_number.upper(), user["user_id"]),
            )
            db.commit()
            flash("KYC identity verification completed and approved.", "success")
            return redirect(url_for("profile"))

    return render_template("profile.html")


# ------------------------------------------------------------------------------
# FR-03: Multi-Modal Transport Discovery & Filtering
# ------------------------------------------------------------------------------
@app.route("/search")
def search():
    from_city = request.args.get("from_city", "").strip()
    to_city = request.args.get("to_city", "").strip()
    transport_type = request.args.get("transport_type", "All").strip()
    max_fare = request.args.get("max_fare", "").strip()
    travel_date = request.args.get("travel_date", "2026-12-05").strip()

    db = get_db()
    query = "SELECT * FROM transport_inventory WHERE 1=1"
    params = []

    if from_city:
        query += " AND LOWER(from_city) LIKE ?"
        params.append(f"%{from_city.lower()}%")
    if to_city:
        query += " AND LOWER(to_city) LIKE ?"
        params.append(f"%{to_city.lower()}%")
    if transport_type and transport_type != "All":
        query += " AND transport_type = ?"
        params.append(transport_type)
    if max_fare:
        try:
            query += " AND fare <= ?"
            params.append(float(max_fare))
        except ValueError:
            pass

    query += " ORDER BY fare ASC"
    options = db.execute(query, params).fetchall()
    cities = sorted(
        list({d["from_city"] for d in DESTINATIONS} | {d["to_city"] for d in DESTINATIONS})
    )
    return render_template(
        "search.html",
        options=options,
        cities=cities,
        from_city=from_city,
        to_city=to_city,
        transport_type=transport_type,
        max_fare=max_fare,
        travel_date=travel_date,
    )


# ------------------------------------------------------------------------------
# FR-04, FR-05, FR-06: Booking Selection, Travel Insurance & Online Payment
# ------------------------------------------------------------------------------
@app.route("/book/<option_id>", methods=["GET", "POST"])
@login_required
def book_option(option_id):
    db = get_db()
    option = db.execute(
        "SELECT * FROM transport_inventory WHERE option_id = ?", (option_id,)
    ).fetchone()
    if not option:
        flash("Selected transport option was not found.", "danger")
        return redirect(url_for("search"))

    travel_date = request.args.get("travel_date", "2026-12-05")

    if request.method == "POST":
        passengers = max(1, min(6, int(request.form.get("passengers", 1))))
        travel_date = request.form.get("travel_date", travel_date)
        insurance_code = request.form.get("insurance_code", "NONE")
        promo_code = request.form.get("promo_code", "").strip().upper()
        payment_method = request.form.get("payment_method", "UPI")
        simulate_outcome = request.form.get("simulate_outcome", "SUCCESS")

        if option["seats_available"] < passengers:
            flash("Insufficient seats available for the selected transport option.", "danger")
            return redirect(url_for("book_option", option_id=option_id, travel_date=travel_date))

        base_fare = round(option["fare"] * passengers, 2)
        selected_plan = next(
            (p for p in INSURANCE_PLANS if p["policy_code"] == insurance_code), None
        )
        insurance_premium = round(selected_plan["premium"] * passengers, 2) if selected_plan else 0.0

        discount = 0.0
        if promo_code in PROMO_CODES:
            rule = PROMO_CODES[promo_code]
            if rule["type"] == "percent":
                discount = round(base_fare * (rule["value"] / 100.0), 2)
            elif rule["type"] == "flat" and base_fare >= 1000:
                discount = rule["value"]

        total_amount = round(max(0.0, base_fare + insurance_premium - discount), 2)

        if simulate_outcome == "FAIL":
            flash(
                f"Payment via {payment_method} failed or was cancelled by gateway. Please retry payment.",
                "danger",
            )
            return render_template(
                "checkout.html",
                option=option,
                travel_date=travel_date,
                insurance_plans=INSURANCE_PLANS,
                promo_codes=PROMO_CODES,
            )

        user = current_user()
        booking_id = f"MMT-{uuid.uuid4().hex[:8].upper()}"
        confirmation_ref = f"PNR{random.randint(100000, 999999)}"
        payment_id = f"PAY-{uuid.uuid4().hex[:8].upper()}"
        txn_ref = f"TXN{random.randint(10000000, 99999999)}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        # Update inventory availability
        db.execute(
            "UPDATE transport_inventory SET seats_available = seats_available - ? WHERE option_id = ?",
            (passengers, option_id),
        )

        # Record booking
        db.execute(
            """
            INSERT INTO bookings (
                booking_id, user_id, option_id, from_city, to_city, transport_type,
                operator, travel_date, passengers, base_fare, insurance_code,
                insurance_premium, discount_amount, total_amount, booking_status,
                confirmation_ref, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Booking Confirmed', ?, ?)
            """,
            (
                booking_id,
                user["user_id"],
                option["option_id"],
                option["from_city"],
                option["to_city"],
                option["transport_type"],
                option["operator"],
                travel_date,
                passengers,
                base_fare,
                insurance_code if selected_plan else None,
                insurance_premium,
                discount,
                total_amount,
                confirmation_ref,
                now_str,
            ),
        )

        # Record payment
        db.execute(
            """
            INSERT INTO payments (
                payment_id, booking_id, user_id, amount, method, payment_status, transaction_ref, paid_at
            ) VALUES (?, ?, ?, ?, ?, 'Success', ?, ?)
            """,
            (
                payment_id,
                booking_id,
                user["user_id"],
                total_amount,
                payment_method,
                txn_ref,
                now_str,
            ),
        )

        # Issue Insurance Policy if opted (FR-06)
        if selected_plan:
            policy_id = f"POL-{uuid.uuid4().hex[:8].upper()}"
            db.execute(
                """
                INSERT INTO insurance_policies (
                    policy_id, booking_id, user_id, policy_code, plan_name, coverage_amount, policy_status, issued_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'Active', ?)
                """,
                (
                    policy_id,
                    booking_id,
                    user["user_id"],
                    selected_plan["policy_code"],
                    selected_plan["plan_name"],
                    selected_plan["coverage_amount"],
                    now_str,
                ),
            )

        db.commit()
        flash(
            f"Booking Confirmed! Reference {confirmation_ref} | Transaction {txn_ref}",
            "success",
        )
        return redirect(url_for("bookings"))

    return render_template(
        "checkout.html",
        option=option,
        travel_date=travel_date,
        insurance_plans=INSURANCE_PLANS,
        promo_codes=PROMO_CODES,
    )


# ------------------------------------------------------------------------------
# FR-04: Booking History & Cancellation
# ------------------------------------------------------------------------------
@app.route("/bookings")
@login_required
def bookings():
    db = get_db()
    user = current_user()
    user_bookings = db.execute(
        """
        SELECT b.*, p.payment_id, p.method AS payment_method, p.payment_status, p.transaction_ref
        FROM bookings b
        LEFT JOIN payments p ON b.booking_id = p.booking_id
        WHERE b.user_id = ?
        ORDER BY b.created_at DESC
        """,
        (user["user_id"],),
    ).fetchall()
    return render_template("bookings.html", bookings=user_bookings)


@app.route("/cancel-booking/<booking_id>", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    db = get_db()
    user = current_user()
    bk = db.execute(
        "SELECT * FROM bookings WHERE booking_id = ? AND user_id = ?",
        (booking_id, user["user_id"]),
    ).fetchone()
    if bk and bk["booking_status"] == "Booking Confirmed":
        db.execute(
            "UPDATE bookings SET booking_status = 'Booking Cancelled' WHERE booking_id = ?",
            (booking_id,),
        )
        db.execute(
            "UPDATE transport_inventory SET seats_available = seats_available + ? WHERE option_id = ?",
            (bk["passengers"], bk["option_id"]),
        )
        db.commit()
        flash(f"Booking {booking_id} has been cancelled and seats released.", "info")
    return redirect(url_for("bookings"))


# ------------------------------------------------------------------------------
# FR-06: Travel Insurance & Emergency Claim Submission
# ------------------------------------------------------------------------------
@app.route("/insurance", methods=["GET", "POST"])
@login_required
def insurance():
    db = get_db()
    user = current_user()

    if request.method == "POST":
        policy_id = request.form.get("policy_id", "").strip()
        emergency_type = request.form.get("emergency_type", "").strip()
        emergency_details = request.form.get("emergency_details", "").strip()

        policy = db.execute(
            "SELECT * FROM insurance_policies WHERE policy_id = ? AND user_id = ?",
            (policy_id, user["user_id"]),
        ).fetchone()
        if not policy:
            flash("Invalid insurance policy selected.", "danger")
        elif len(emergency_details) < 8:
            flash("Please provide clear details of the emergency for claim verification.", "danger")
        else:
            claim_id = f"CLM-{uuid.uuid4().hex[:8].upper()}"
            db.execute(
                """
                INSERT INTO insurance_claims (
                    claim_id, policy_id, user_id, emergency_type, emergency_details, claim_status, submitted_at
                ) VALUES (?, ?, ?, ?, ?, 'Claim Pending', ?)
                """,
                (
                    claim_id,
                    policy_id,
                    user["user_id"],
                    emergency_type,
                    emergency_details,
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                ),
            )
            db.commit()
            flash(f"Emergency insurance claim {claim_id} submitted for review.", "success")
            return redirect(url_for("insurance"))

    policies = db.execute(
        "SELECT * FROM insurance_policies WHERE user_id = ? ORDER BY issued_at DESC",
        (user["user_id"],),
    ).fetchall()
    claims = db.execute(
        """
        SELECT c.*, p.plan_name, p.booking_id
        FROM insurance_claims c
        JOIN insurance_policies p ON c.policy_id = p.policy_id
        WHERE c.user_id = ?
        ORDER BY c.submitted_at DESC
        """,
        (user["user_id"],),
    ).fetchall()
    return render_template("insurance.html", policies=policies, claims=claims, plans=INSURANCE_PLANS)


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
