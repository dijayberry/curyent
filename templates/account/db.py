import sqlite3
import os
import secrets
import time
import hashlib
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

# Database file path (centralized in base folder)
DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'base', 'curyent.db')
FREE_DEVICE_ACCOUNT_LIMIT = 3
DEVICE_SUBSCRIPTION_AMOUNT = 133
DEVICE_SUBSCRIPTION_SECONDS = 30 * 24 * 60 * 60


class DeviceAccountLimitError(Exception):
    """Raised when a browser profile has used its free account allowance."""


def get_device_account_status(device_hash, now=None):
    """Return the account count and current extra-account entitlement for a browser profile."""
    if now is None:
        now = time.time()
    conn = get_db()
    try:
        account_count = conn.execute(
            'SELECT COUNT(*) FROM device_account_links WHERE device_hash = ?', (device_hash,)
        ).fetchone()[0]
        subscription = conn.execute(
            'SELECT expires_at FROM device_subscriptions WHERE device_hash = ?', (device_hash,)
        ).fetchone()
        expires_at = subscription['expires_at'] if subscription else None
        active = expires_at is not None and expires_at > now
        return {
            'account_count': account_count,
            'free_limit': FREE_DEVICE_ACCOUNT_LIMIT,
            'subscription_active': active,
            'expires_at': expires_at,
            'can_create_account': account_count < FREE_DEVICE_ACCOUNT_LIMIT or active,
        }
    finally:
        conn.close()


def get_db():
    """Get a database connection."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def reset_db():
    """Delete and recreate the database from scratch, clearing all data.
    If the file is locked, drop all tables instead of deleting the file."""
    if os.path.exists(DB_PATH):
        try:
            os.remove(DB_PATH)
        except PermissionError:
            # File is locked — drop all tables to clear data in place
            conn = get_db()
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = cursor.fetchall()
            for table in tables:
                cursor.execute(f"DROP TABLE IF EXISTS {table['name']}")
            conn.commit()
            conn.close()
    init_db()


def init_db():
    """Initialize the database and create tables if they don't exist."""
    conn = get_db()
    cursor = conn.cursor()

    # Create users table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            title TEXT DEFAULT '',
            phone TEXT,
            location TEXT,
            profile_image TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Add title column to existing databases that don't have it
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN title TEXT DEFAULT ''")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Existing accounts remain active unless an administrator suspends them.
    try:
        cursor.execute('ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1')
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Create dj_equipment table for DJ-specific data
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS dj_equipment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            pc_model TEXT,
            controller_model TEXT,
            mixer_model TEXT,
            speakers_model TEXT,
            speakers_quantity INTEGER,
            generator_model TEXT,
            generator_power REAL,
            projector_model TEXT,
            microphones_model TEXT,
            microphones_quantity INTEGER,
            instruments_name TEXT,
            instruments_quantity INTEGER,
            total_per_event REAL,
            national_id TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    # Migrate old 'daily_rate' column to 'total_per_event' in dj_equipment (for existing databases)
    try:
        cursor.execute("ALTER TABLE dj_equipment RENAME COLUMN daily_rate TO total_per_event")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already named total_per_event or table doesn't have daily_rate

    # Add verification image columns to dj_equipment (for existing databases)
    verification_image_columns = [
        "mixer_image TEXT",
        "speakers_image TEXT",
        "generator_image TEXT",
        "microphones_image TEXT",
        "instruments_image TEXT",
    ]
    for col_def in verification_image_columns:
        col_name = col_def.split()[0]
        try:
            cursor.execute(f"ALTER TABLE dj_equipment ADD COLUMN {col_def}")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # Column already exists

    # Create otp_codes table for phone verification
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS otp_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            otp_code TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at REAL NOT NULL,
            is_used INTEGER DEFAULT 0
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS webauthn_registration_challenges (
            ticket TEXT PRIMARY KEY,
            challenge BLOB NOT NULL,
            user_handle BLOB NOT NULL,
            username TEXT NOT NULL,
            email TEXT NOT NULL,
            registration_path TEXT NOT NULL,
            expires_at REAL NOT NULL,
            verified INTEGER NOT NULL DEFAULT 0,
            credential_id BLOB,
            credential_public_key BLOB,
            sign_count INTEGER,
            transports TEXT
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS webauthn_authentication_challenges (
            ticket TEXT PRIMARY KEY,
            challenge BLOB NOT NULL,
            expires_at REAL NOT NULL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS webauthn_credentials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            credential_id BLOB UNIQUE NOT NULL,
            credential_public_key BLOB NOT NULL,
            user_handle BLOB UNIQUE NOT NULL,
            sign_count INTEGER NOT NULL DEFAULT 0,
            transports TEXT NOT NULL DEFAULT '[]',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS device_account_links (
            device_hash TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (device_hash, user_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS device_subscriptions (
            device_hash TEXT PRIMARY KEY,
            expires_at REAL NOT NULL,
            paid_at REAL NOT NULL,
            last_payment_id TEXT NOT NULL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS device_subscription_payments (
            payment_id TEXT PRIMARY KEY,
            device_hash TEXT NOT NULL,
            phone TEXT NOT NULL,
            expected_amount INTEGER NOT NULL,
            checkout_request_id TEXT UNIQUE,
            merchant_request_id TEXT,
            status TEXT NOT NULL,
            callback_amount INTEGER,
            receipt_number TEXT,
            created_at REAL NOT NULL,
            paid_at REAL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS site_daily_analytics (
            day TEXT PRIMARY KEY,
            page_views INTEGER NOT NULL DEFAULT 0,
            registrations INTEGER NOT NULL DEFAULT 0
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS site_daily_visitors (
            day TEXT NOT NULL,
            visitor_hash TEXT NOT NULL,
            PRIMARY KEY (day, visitor_hash)
        )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_site_daily_visitors_day ON site_daily_visitors(day)')

    # Create event_venues table for venue data
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS event_venues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            venue_name TEXT,
            venue_type TEXT,
            capacity INTEGER,
            amenities TEXT,
            event_description TEXT,
            daily_rate REAL,
            national_id TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    # Create photographer_profiles table for photographer data
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS photographer_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            business_name TEXT,
            specialization TEXT,
            experience INTEGER,
            camera_equipment TEXT,
            services TEXT,
            photographer_description TEXT,
            daily_rate REAL,
            national_id TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    # Create tent_inventory table for tent rental data
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tent_inventory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            business_name TEXT,
            tent_types TEXT,
            tent_sizes TEXT,
            total_tents INTEGER,
            additional_equipment TEXT,
            delivery TEXT,
            delivery_areas TEXT,
            tent_description TEXT,
            daily_rate REAL,
            national_id TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    # Create caterer_profiles table for catering data
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS caterer_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            business_name TEXT,
            cuisine_type TEXT,
            per_person_rate REAL,
            max_guests INTEGER,
            min_guests INTEGER,
            menu_items TEXT,
            services TEXT,
            dietary_options TEXT,
            caterer_description TEXT,
            daily_rate REAL,
            national_id TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    ''')

    conn.commit()
    conn.close()


def record_site_page_view(visitor_id, visit_date=None):
    """Record an eligible page view and one anonymous unique visitor per day."""
    if not visitor_id:
        return
    if visit_date is None:
        visit_date = datetime.now(timezone.utc).date().isoformat()
    visitor_hash = hashlib.sha256(visitor_id.encode('utf-8')).hexdigest()
    conn = get_db()
    try:
        conn.execute('''
            INSERT INTO site_daily_analytics (day, page_views)
            VALUES (?, 1)
            ON CONFLICT(day) DO UPDATE SET page_views = page_views + 1
        ''', (visit_date,))
        conn.execute(
            'INSERT OR IGNORE INTO site_daily_visitors (day, visitor_hash) VALUES (?, ?)',
            (visit_date, visitor_hash),
        )
        conn.execute(
            "DELETE FROM site_daily_visitors WHERE day < date(?, '-29 days')",
            (visit_date,),
        )
        conn.commit()
    finally:
        conn.close()


def get_site_analytics(days=30, today=None):
    """Return page-view, approximate visitor, and signup totals for a short period."""
    days = max(1, min(int(days), 30))
    end_date = date.fromisoformat(today) if today else datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=days - 1)
    start_day = start_date.isoformat()
    end_day = end_date.isoformat()

    conn = get_db()
    try:
        stat_rows = conn.execute('''
            SELECT day, page_views, registrations
            FROM site_daily_analytics
            WHERE day BETWEEN ? AND ?
        ''', (start_day, end_day)).fetchall()
        visitor_rows = conn.execute('''
            SELECT day, COUNT(*) AS unique_visitors
            FROM site_daily_visitors
            WHERE day BETWEEN ? AND ?
            GROUP BY day
        ''', (start_day, end_day)).fetchall()
        period_unique_visitors = conn.execute('''
            SELECT COUNT(DISTINCT visitor_hash)
            FROM site_daily_visitors
            WHERE day BETWEEN ? AND ?
        ''', (start_day, end_day)).fetchone()[0]
    finally:
        conn.close()

    by_day = {
        (start_date + timedelta(days=index)).isoformat(): {
            'page_views': 0, 'unique_visitors': 0, 'registrations': 0,
        }
        for index in range(days)
    }
    for row in stat_rows:
        by_day[row['day']]['page_views'] = row['page_views']
        by_day[row['day']]['registrations'] = row['registrations']
    for row in visitor_rows:
        by_day[row['day']]['unique_visitors'] = row['unique_visitors']

    period = {
        key: sum(values[key] for values in by_day.values())
        for key in ('page_views', 'unique_visitors', 'registrations')
    }
    period['unique_visitors'] = period_unique_visitors
    conversion_percentage = round(
        period['registrations'] / period['unique_visitors'] * 100, 1
    ) if period['unique_visitors'] else 0
    return {
        'today': by_day[end_day],
        'period': period,
        'conversion_percentage': conversion_percentage,
        'days': [
            {'date': day, **by_day[day]}
            for day in reversed(list(by_day))
        ],
        'period_days': days,
    }


def _record_successful_registration(cursor, registered_on=None):
    """Increment the signup metric inside the same transaction as account creation."""
    if registered_on is None:
        registered_on = datetime.now(timezone.utc).date().isoformat()
    cursor.execute('''
        INSERT INTO site_daily_analytics (day, registrations)
        VALUES (?, 1)
        ON CONFLICT(day) DO UPDATE SET registrations = registrations + 1
    ''', (registered_on,))


def create_device_subscription_payment(device_hash, phone, now=None):
    """Reserve one subscription payment, reusing an existing unresolved request."""
    if now is None:
        now = time.time()
    conn = get_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        account_count = conn.execute(
            'SELECT COUNT(*) FROM device_account_links WHERE device_hash = ?', (device_hash,)
        ).fetchone()[0]
        subscription = conn.execute(
            'SELECT expires_at FROM device_subscriptions WHERE device_hash = ?', (device_hash,)
        ).fetchone()
        if account_count < FREE_DEVICE_ACCOUNT_LIMIT or (
                subscription and subscription['expires_at'] > now):
            conn.commit()
            return {'eligible': False, 'can_create_account': True}

        pending = conn.execute('''
            SELECT payment_id, status FROM device_subscription_payments
            WHERE device_hash = ? AND status IN ('initiating', 'pending')
            ORDER BY created_at DESC LIMIT 1
        ''', (device_hash,)).fetchone()
        if pending:
            conn.commit()
            return {
                'eligible': True,
                'payment_id': pending['payment_id'],
                'existing': True,
                'status': pending['status'],
            }

        payment_id = secrets.token_urlsafe(24)
        conn.execute('''
            INSERT INTO device_subscription_payments
                (payment_id, device_hash, phone, expected_amount, status, created_at)
            VALUES (?, ?, ?, ?, 'initiating', ?)
        ''', (payment_id, device_hash, phone, DEVICE_SUBSCRIPTION_AMOUNT, now))
        conn.commit()
        return {'eligible': True, 'payment_id': payment_id, 'existing': False, 'status': 'initiating'}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_device_subscription_request(payment_id, checkout_request_id, merchant_request_id, accepted):
    """Store Daraja identifiers for a prompt or mark a rejected request as failed."""
    conn = get_db()
    try:
        cursor = conn.execute('''
            UPDATE device_subscription_payments
            SET checkout_request_id = ?, merchant_request_id = ?, status = ?
            WHERE payment_id = ? AND status = 'initiating'
        ''', (checkout_request_id, merchant_request_id, 'pending' if accepted else 'failed', payment_id))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def get_device_subscription_payment(payment_id, device_hash):
    """Return a payment only to the browser profile that initiated it."""
    conn = get_db()
    try:
        row = conn.execute('''
            SELECT payment_id, status, expected_amount, callback_amount, receipt_number, paid_at
            FROM device_subscription_payments
            WHERE payment_id = ? AND device_hash = ?
        ''', (payment_id, device_hash)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def apply_device_subscription_callback(checkout_request_id, merchant_request_id, success,
                                       amount=None, receipt_number=None, now=None):
    """Correlate a Daraja callback and grant one idempotent 30-day device pass."""
    if now is None:
        now = time.time()
    conn = get_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        payment = conn.execute('''
            SELECT * FROM device_subscription_payments WHERE checkout_request_id = ?
        ''', (checkout_request_id,)).fetchone()
        if not payment:
            conn.rollback()
            return {'valid': False, 'status': 'unknown'}
        if payment['merchant_request_id'] != merchant_request_id:
            conn.rollback()
            return {'valid': False, 'status': 'request_mismatch'}
        if payment['status'] != 'pending':
            conn.commit()
            return {'valid': True, 'status': payment['status']}

        if not success:
            conn.execute('''
                UPDATE device_subscription_payments SET status = 'failed'
                WHERE payment_id = ? AND status = 'pending'
            ''', (payment['payment_id'],))
            conn.commit()
            return {'valid': True, 'status': 'failed'}

        if amount != payment['expected_amount'] or not receipt_number:
            conn.execute('''
                UPDATE device_subscription_payments
                SET status = 'amount_mismatch', callback_amount = ?, receipt_number = ?
                WHERE payment_id = ? AND status = 'pending'
            ''', (amount, str(receipt_number) if receipt_number else None, payment['payment_id']))
            conn.commit()
            return {'valid': True, 'status': 'amount_mismatch'}

        conn.execute('''
            UPDATE device_subscription_payments
            SET status = 'paid', callback_amount = ?, receipt_number = ?, paid_at = ?
            WHERE payment_id = ? AND status = 'pending'
        ''', (amount, str(receipt_number), now, payment['payment_id']))
        conn.execute('''
            INSERT INTO device_subscriptions (device_hash, expires_at, paid_at, last_payment_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(device_hash) DO UPDATE SET
                expires_at = excluded.expires_at,
                paid_at = excluded.paid_at,
                last_payment_id = excluded.last_payment_id
        ''', (payment['device_hash'], now + DEVICE_SUBSCRIPTION_SECONDS, now, payment['payment_id']))
        conn.commit()
        return {
            'valid': True,
            'status': 'paid',
            'device_hash': payment['device_hash'],
            'expires_at': now + DEVICE_SUBSCRIPTION_SECONDS,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def username_exists(username):
    """Check if a username already exists in the database."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id FROM users WHERE username = ?', (username,))
    result = cursor.fetchone()
    conn.close()
    return result is not None


def email_exists(email):
    """Check if an email already exists in the database."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id FROM users WHERE email = ?', (email,))
    result = cursor.fetchone()
    conn.close()
    return result is not None


def register_user(username, email, password, role, phone=None, location=None, profile_image=None, title='',
                  webauthn_ticket=None, registration_path=None, device_hash=None):
    """Register a user only when its verified passkey ticket is valid."""
    if not webauthn_ticket or not registration_path:
        return None

    # Hash the password before storing
    hashed_password = generate_password_hash(password)
    
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute('BEGIN IMMEDIATE')
        cursor.execute('''
            SELECT * FROM webauthn_registration_challenges
            WHERE ticket = ? AND verified = 1 AND expires_at > ?
        ''', (webauthn_ticket, time.time()))
        pending_registration = cursor.fetchone()
        if (not pending_registration or pending_registration['username'] != username or
                pending_registration['email'].lower() != email.lower() or
                pending_registration['registration_path'] != registration_path):
            conn.rollback()
            conn.close()
            return None

        if device_hash:
            account_count = cursor.execute(
                'SELECT COUNT(*) FROM device_account_links WHERE device_hash = ?', (device_hash,)
            ).fetchone()[0]
            subscription = cursor.execute(
                'SELECT expires_at FROM device_subscriptions WHERE device_hash = ?', (device_hash,)
            ).fetchone()
            if account_count >= FREE_DEVICE_ACCOUNT_LIMIT and not (
                    subscription and subscription['expires_at'] > time.time()):
                conn.rollback()
                conn.close()
                raise DeviceAccountLimitError('The browser profile needs an active monthly pass to add another account.')

        cursor.execute(
            'INSERT INTO users (username, email, password, role, title, phone, location, profile_image) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (username, email, hashed_password, role, title, phone, location, profile_image)
        )
        user_id = cursor.lastrowid

        cursor.execute('''
            INSERT INTO webauthn_credentials
                (user_id, credential_id, credential_public_key, user_handle, sign_count, transports)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, pending_registration['credential_id'],
              pending_registration['credential_public_key'], pending_registration['user_handle'],
              pending_registration['sign_count'], pending_registration['transports']))
        cursor.execute('DELETE FROM webauthn_registration_challenges WHERE ticket = ?', (webauthn_ticket,))
        if device_hash:
            cursor.execute('''
                INSERT INTO device_account_links (device_hash, user_id, created_at)
                VALUES (?, ?, ?)
            ''', (device_hash, user_id, time.time()))

        _record_successful_registration(cursor)

        conn.commit()
        conn.close()
        return user_id
    except sqlite3.IntegrityError:
        conn.close()
        return None


def save_webauthn_registration_challenge(ticket, challenge, user_handle, username, email,
                                          registration_path, expires_at):
    conn = get_db()
    try:
        conn.execute('DELETE FROM webauthn_registration_challenges WHERE expires_at <= ?', (time.time(),))
        conn.execute('DELETE FROM webauthn_authentication_challenges WHERE expires_at <= ?', (time.time(),))
        conn.execute('''
            INSERT INTO webauthn_registration_challenges
                (ticket, challenge, user_handle, username, email, registration_path, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (ticket, challenge, user_handle, username, email, registration_path, expires_at))
        conn.commit()
    finally:
        conn.close()


def get_webauthn_registration_challenge(ticket):
    conn = get_db()
    try:
        row = conn.execute(
            'SELECT * FROM webauthn_registration_challenges WHERE ticket = ?', (ticket,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def validate_webauthn_registration(ticket, username, email, registration_path):
    pending = get_webauthn_registration_challenge(ticket)
    return bool(
        pending and pending['verified'] and pending['expires_at'] > time.time() and
        pending['username'] == username and pending['email'].lower() == email.lower() and
        pending['registration_path'] == registration_path
    )


def mark_webauthn_registration_verified(ticket, credential_id, credential_public_key,
                                        sign_count, transports):
    conn = get_db()
    try:
        cursor = conn.execute('''
            UPDATE webauthn_registration_challenges
            SET verified = 1, credential_id = ?, credential_public_key = ?, sign_count = ?, transports = ?
            WHERE ticket = ? AND verified = 0 AND expires_at > ?
        ''', (credential_id, credential_public_key, sign_count, transports, ticket, time.time()))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def save_webauthn_authentication_challenge(ticket, challenge, expires_at):
    conn = get_db()
    try:
        conn.execute('DELETE FROM webauthn_authentication_challenges WHERE expires_at <= ?', (time.time(),))
        conn.execute('''
            INSERT INTO webauthn_authentication_challenges (ticket, challenge, expires_at)
            VALUES (?, ?, ?)
        ''', (ticket, challenge, expires_at))
        conn.commit()
    finally:
        conn.close()


def get_webauthn_authentication_challenge(ticket):
    conn = get_db()
    try:
        row = conn.execute(
            'SELECT * FROM webauthn_authentication_challenges WHERE ticket = ?', (ticket,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_webauthn_credential(credential_id):
    conn = get_db()
    try:
        row = conn.execute('''
            SELECT c.*, u.username
            FROM webauthn_credentials c
            JOIN users u ON u.id = c.user_id
            WHERE c.credential_id = ? AND u.is_active = 1
        ''', (credential_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def complete_webauthn_authentication(ticket, credential_id, new_sign_count):
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute('''
            DELETE FROM webauthn_authentication_challenges
            WHERE ticket = ? AND expires_at > ?
        ''', (ticket, time.time()))
        if cursor.rowcount != 1:
            conn.rollback()
            return False
        cursor.execute('''
            UPDATE webauthn_credentials SET sign_count = ?
            WHERE credential_id = ? AND user_id IN (SELECT id FROM users WHERE is_active = 1)
        ''', (new_sign_count, credential_id))
        if cursor.rowcount != 1:
            conn.rollback()
            return False
        conn.commit()
        return True
    finally:
        conn.close()


def get_user_by_username(username):
    """Get a user by username."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE username = ?', (username,))
    user = cursor.fetchone()
    conn.close()
    return user


def get_user_by_email(email):
    """Get a user by email."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE email = ?', (email,))
    user = cursor.fetchone()
    conn.close()
    return user


def user_is_active(user_id):
    """Return whether an account exists and is enabled for sign-in and use."""
    conn = get_db()
    try:
        row = conn.execute('SELECT is_active FROM users WHERE id = ?', (user_id,)).fetchone()
        return bool(row and row['is_active'])
    finally:
        conn.close()


# =========================
# OTP Functions
# =========================

def save_otp_code(phone, otp_code, expiry_seconds=300):
    """Save an OTP code to the database with expiration time."""
    conn = get_db()
    cursor = conn.cursor()
    expires_at = time.time() + expiry_seconds
    cursor.execute(
        'INSERT INTO otp_codes (phone, otp_code, expires_at) VALUES (?, ?, ?)',
        (phone, otp_code, expires_at)
    )
    conn.commit()
    conn.close()


def get_otp_code(phone):
    """
    Get the latest OTP code for a phone number.
    Returns None if no code exists or if the code has expired.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        'SELECT otp_code, expires_at, is_used FROM otp_codes WHERE phone = ? ORDER BY id DESC LIMIT 1',
        (phone,)
    )
    result = cursor.fetchone()
    conn.close()
    
    if result is None:
        return None
    
    # Check if expired
    if time.time() > result['expires_at']:
        return None
    
    # Check if already used
    if result['is_used']:
        return None
    
    return result['otp_code']


def mark_otp_as_used(phone):
    """Mark the latest OTP code for a phone number as used."""
    conn = get_db()
    cursor = conn.cursor()
    # SQLite does not support ORDER BY + LIMIT in UPDATE, so use a subquery
    cursor.execute(
        'UPDATE otp_codes SET is_used = 1 WHERE id = (SELECT id FROM otp_codes WHERE phone = ? AND is_used = 0 ORDER BY id DESC LIMIT 1)',
        (phone,)
    )
    conn.commit()
    conn.close()


def verify_otp(phone, user_code):
    """
    Verify an OTP code for a phone number.
    Returns True if the code matches and is not expired.
    """
    stored_code = get_otp_code(phone)
    
    if stored_code is None:
        return False
    
    if stored_code.strip() == user_code.strip():
        mark_otp_as_used(phone)
        return True
    
    return False


def login_user(identifier, password):
    """
    Authenticate a user by email or username and password.
    Returns the user row if credentials are valid, None otherwise.
    Password is verified using secure hash comparison.
    """
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE (email = ? OR username = ?) AND is_active = 1',
                   (identifier, identifier))
    user = cursor.fetchone()
    conn.close()
    
    if user and check_password_hash(user['password'], password):
        return user
    return None
