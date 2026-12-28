"""
Book module — intermediary for booking-related logic.

Booking lifecycle:
  1. booker creates booking (status: pending) — includes event start/end dates
  2. booked person accepts or declines
  3. If accepted, system waits until event_start_date approaches
  4. Booked person is notified to approve service delivery
  5. If approved, payout is scheduled for 2 hours before the event end time
  6. If not approved, ask booked person for rejection reason
"""
import sqlite3
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import Blueprint, render_template, jsonify, request, session

# Booking database file path (separate from curyent.db)
BOOK_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'base', 'booking.db')

# Import the main db module to read users and their profiles
import templates.account.db as main_db

# Import the profile module to read profile tables from probase.db
import templates.profile.profile as profile_module

# Import notification helper to create automatic notifications
import templates.notifications.noti as noti_module

# Import M-Pesa payment module (now in the same package)
import templates.book.mpesa as mpesa_module

book_bp = Blueprint('book', __name__)
EVENT_TIMEZONE = timezone(timedelta(hours=3))
BOOKING_PLATFORM_FEE_RATE = Decimal('0.22')


def get_book_db():
    """Get a connection to the booking database."""
    conn = sqlite3.connect(BOOK_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# Map of provider roles to their profile tables and rate columns
ROLE_RATE_MAP = {
    'dj': ('dj_equipment', 'total_per_event'),
    'photographer': ('photographer_profiles', 'daily_rate'),
    'caterer': ('caterer_profiles', 'daily_rate'),
    'venue': ('event_venues', 'daily_rate'),
    'event': ('event_venues', 'daily_rate'),
    'tent': ('tent_inventory', 'daily_rate'),
    'tents': ('tent_inventory', 'daily_rate'),
}
CANONICAL_PROVIDER_ROLES = {
    'dj': 'dj',
    'photographer': 'photographer',
    'caterer': 'caterer',
    'venue': 'venue',
    'event': 'venue',
    'tent': 'tent',
    'tents': 'tent',
}


def get_event_day_count(event_start_date, event_end_date=None):
    """Return inclusive event days, treating a missing end date as a one-day event."""
    try:
        start = date.fromisoformat(str(event_start_date))
        end = date.fromisoformat(str(event_end_date)) if event_end_date else start
    except (TypeError, ValueError):
        raise ValueError('Enter valid event dates in YYYY-MM-DD format.')

    if end < start:
        raise ValueError('Event end date cannot be before the start date.')
    return (end - start).days + 1


def get_event_duration_days(event_start_date, event_end_date, start_time, end_time):
    """Round event duration up to whole 24-hour periods, with a minimum of one."""
    get_event_day_count(event_start_date, event_end_date)
    try:
        start_day = date.fromisoformat(str(event_start_date))
        end_day = date.fromisoformat(str(event_end_date)) if event_end_date else start_day
        parsed_start_time = datetime.strptime(str(start_time), '%H:%M').time()
        parsed_end_time = datetime.strptime(str(end_time), '%H:%M').time()
    except (TypeError, ValueError):
        raise ValueError('Enter valid event dates and times.')

    start = datetime.combine(start_day, parsed_start_time)
    end = datetime.combine(end_day, parsed_end_time)
    duration = end - start
    if duration <= timedelta(0):
        raise ValueError('Event end date and time must be after the start date and time.')
    return duration.days + bool(duration.seconds or duration.microseconds)


def round_kes(amount):
    """Round a non-negative KES amount to the whole shillings accepted by Daraja."""
    return amount.quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def calculate_booking_total(provider_payout):
    """Add the 22% platform fee to the rounded provider payout and round to KES."""
    return round_kes(provider_payout * (Decimal('1') + BOOKING_PLATFORM_FEE_RATE))


def get_billable_days(booked_role, event_start_date, event_end_date=None, start_time=None, end_time=None):
    """DJs and tent packages charge per event; daily providers charge per 24-hour period."""
    canonical_role = CANONICAL_PROVIDER_ROLES.get(str(booked_role or '').strip().lower())
    if not canonical_role:
        raise ValueError('Select a valid provider role.')
    if start_time is not None or end_time is not None:
        if not start_time or not end_time:
            raise ValueError('Event start and end time are required.')
        duration_days = get_event_duration_days(
            event_start_date, event_end_date, start_time, end_time
        )
    else:
        duration_days = get_event_day_count(event_start_date, event_end_date)
    if canonical_role in ('dj', 'tent'):
        return 1
    return duration_days


def get_provider_rate(provider_id, booked_role):
    """Read a provider's current unit rate from their role-specific profile."""
    role = str(booked_role or '').strip().lower()
    canonical_role = CANONICAL_PROVIDER_ROLES.get(role)
    rate_mapping = ROLE_RATE_MAP.get(role)
    if not canonical_role or not rate_mapping:
        return None

    table_name, rate_column = rate_mapping
    conn = main_db.get_db()
    try:
        inventory_column = ', p.total_tents AS inventory_count' if canonical_role == 'tent' else ''
        row = conn.execute(f'''
            SELECT u.role, p.{rate_column} AS unit_rate{inventory_column}
            FROM users u
            JOIN {table_name} p ON p.user_id = u.id
            WHERE u.id = ? AND u.is_active = 1
        ''', (provider_id,)).fetchone()
    finally:
        conn.close()

    if not row or CANONICAL_PROVIDER_ROLES.get(str(row['role']).lower()) != canonical_role:
        return None
    try:
        rate = Decimal(str(row['unit_rate']))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not rate.is_finite() or rate <= 0:
        return None
    if canonical_role == 'tent':
        try:
            inventory_count = int(row['inventory_count'])
        except (TypeError, ValueError):
            return None
        if inventory_count < 1:
            return None
        rate *= inventory_count
    return rate


def get_booking_payout_amount(booking):
    """Calculate provider payout using the billable-day snapshot stored with the booking."""
    try:
        unit_rate = Decimal(str(booking['daily_rate']))
        billable_days = int(booking['billable_days'] or 1)
    except (InvalidOperation, TypeError, ValueError, KeyError):
        return 0
    if not unit_rate.is_finite() or unit_rate <= 0 or billable_days < 1:
        return 0
    return float(round_kes(unit_rate * billable_days))


def add_booking_price_breakdown(booking):
    """Add the gross booking amount and effective discount rate for display."""
    total_amount = Decimal(str(booking.get('total_amount') or 0))
    discount_amount = Decimal(str(booking.get('discount_amount') or 0))
    booking_amount = total_amount + discount_amount
    discount_percentage = Decimal('0')
    if booking_amount > 0:
        discount_percentage = (discount_amount / booking_amount * Decimal('100')).quantize(
            Decimal('0.1'), rounding=ROUND_HALF_UP
        )
    booking['booking_amount'] = float(booking_amount)
    booking['discount_display_percentage'] = float(discount_percentage)
    return booking


def get_event_end_datetime(booking):
    """Return the event end in East Africa Time when its end time is known."""
    event_end_date = booking['event_end_date']
    if not event_end_date:
        return None

    event_end_text = str(event_end_date)
    try:
        event_end = datetime.fromisoformat(event_end_text)
    except ValueError:
        return None

    if len(event_end_text) <= 10:
        end_time = booking['end_time']
        if not end_time:
            return None
        try:
            parsed_time = datetime.strptime(str(end_time), '%H:%M').time()
        except ValueError:
            return None
        event_end = datetime.combine(event_end.date(), parsed_time)

    if event_end.tzinfo is None:
        return event_end.replace(tzinfo=EVENT_TIMEZONE)
    return event_end.astimezone(EVENT_TIMEZONE)


def apply_popularity_bonus(provider_id, booked_role):
    """
    When a provider is paid for a booking, check if they've crossed 10 paid events.
    If so, increase their daily rate by 0.02% (0.0002 multiplier) as a popularity bonus.

    Returns a dict with bonus info or None if no bonus applied.
    """
    if booked_role not in ROLE_RATE_MAP:
        return None

    table_name, rate_column = ROLE_RATE_MAP[booked_role]

    # Count paid bookings for this provider
    book_conn = get_book_db()
    book_cur = book_conn.cursor()
    book_cur.execute(
        'SELECT COUNT(*) as count FROM bookings WHERE booked_id = ? AND payout_status = ?',
        (provider_id, 'paid')
    )
    paid_count = book_cur.fetchone()['count']
    book_conn.close()

    # Only apply bonus when crossing the 10 threshold (on the 11th, 12th, 13th... paid booking)
    if paid_count <= 10:
        return None

    # Get current rate from curyent.db
    main_conn = main_db.get_db()
    main_cur = main_conn.cursor()
    main_cur.execute(f'SELECT {rate_column} FROM {table_name} WHERE user_id = ?', (provider_id,))
    row = main_cur.fetchone()
    if not row:
        main_conn.close()
        return None

    current_rate = row[rate_column]
    if not current_rate or current_rate <= 0:
        main_conn.close()
        return None

    # Calculate bonus: 0.02% increase per paid booking above 10
    # Each booking above 10 adds 0.02% to the original rate
    bookings_above_10 = paid_count - 10
    bonus_percentage = bookings_above_10 * 0.02
    bonus_amount = current_rate * (bonus_percentage / 100.0)
    new_rate = current_rate + bonus_amount

    # Update the rate in the database
    main_cur.execute(
        f'UPDATE {table_name} SET {rate_column} = ? WHERE user_id = ?',
        (new_rate, provider_id)
    )
    main_conn.commit()
    main_conn.close()

    return {
        'paid_count': paid_count,
        'bonus_percentage': bonus_percentage,
        'bonus_amount': bonus_amount,
        'old_rate': current_rate,
        'new_rate': new_rate,
    }


def reset_book_db():
    """Delete and recreate the booking database from scratch, clearing all data.
    If the file is locked, drop all tables instead of deleting the file."""
    if os.path.exists(BOOK_DB_PATH):
        try:
            os.remove(BOOK_DB_PATH)
        except PermissionError:
            # File is locked — drop all tables to clear data in place
            conn = get_book_db()
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = cursor.fetchall()
            for table in tables:
                cursor.execute(f"DROP TABLE IF EXISTS {table['name']}")
            conn.commit()
            conn.close()
    init_book_db()
    sync_users_to_book_db()


def sync_users_to_book_db():
    """Sync the users table from curyent.db into booking.db so JOIN queries work."""
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT * FROM users')
        users = main_cursor.fetchall()
        main_conn.close()

        book_conn = get_book_db()
        book_cursor = book_conn.cursor()
        book_cursor.execute('''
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
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        book_conn.commit()

        # Add missing columns if they don't exist (for existing databases)
        try:
            book_cursor.execute('ALTER TABLE users ADD COLUMN profile_image TEXT')
            book_conn.commit()
        except sqlite3.OperationalError:
            pass
        try:
            book_cursor.execute("ALTER TABLE users ADD COLUMN title TEXT DEFAULT ''")
            book_conn.commit()
        except sqlite3.OperationalError:
            pass

        # Delete existing users and re-insert to keep in sync
        book_cursor.execute('DELETE FROM users')
        for u in users:
            book_cursor.execute('''
                INSERT OR REPLACE INTO users (id, username, email, password, role, title, phone, location, profile_image, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (u['id'], u['username'], u['email'], u['password'], u['role'], u['title'], u['phone'], u['location'], u['profile_image'], u['created_at']))
        book_conn.commit()
        book_conn.close()
    except Exception:
        pass  # Users table may not exist yet in curyent.db on first run


def init_book_db():
    """Initialize the booking database tables."""
    conn = get_book_db()
    cursor = conn.cursor()

    # Bookings table — extended with approval and payout columns
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booker_id INTEGER NOT NULL,
            booked_id INTEGER NOT NULL,
            booked_role TEXT NOT NULL,
            daily_rate REAL NOT NULL,
            billable_days INTEGER NOT NULL DEFAULT 1,
            charging_fee REAL NOT NULL,
            total_amount REAL NOT NULL,
            status TEXT DEFAULT 'pending',
            event_start_date TEXT,
            event_end_date TEXT,
            approval_status TEXT DEFAULT 'not_requested',
            payout_status TEXT DEFAULT 'not_started',
            rejection_reason TEXT,
            approved_at TIMESTAMP,
            payout_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (booker_id) REFERENCES users(id),
            FOREIGN KEY (booked_id) REFERENCES users(id)
        )
    ''')

    # STK Push requests link Daraja callbacks to the booking that initiated payment.
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS mpesa_stk_requests (
            checkout_request_id TEXT PRIMARY KEY,
            merchant_request_id TEXT NOT NULL,
            booking_id INTEGER NOT NULL,
            expected_amount INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            mpesa_receipt_number TEXT,
            callback_amount INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (booking_id) REFERENCES bookings(id)
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS mpesa_b2c_payouts (
            payout_id TEXT PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            conversation_id TEXT UNIQUE,
            originator_conversation_id TEXT UNIQUE,
            expected_amount INTEGER NOT NULL,
            recipient_phone TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'initiating',
            result_code INTEGER,
            result_description TEXT,
            callback_amount INTEGER,
            transaction_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (booking_id) REFERENCES bookings(id)
        )
    ''')

    # Service approval requests table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS service_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER NOT NULL,
            requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            responded_at TIMESTAMP,
            approved INTEGER DEFAULT 0,
            rejection_reason TEXT,
            reminder_sent INTEGER DEFAULT 0,
            FOREIGN KEY (booking_id) REFERENCES bookings(id)
        )
    ''')

    # Celebration types table — shared list of celebration types
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS celebration_types (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # Seed default celebration types if table is empty
    cursor.execute('SELECT COUNT(*) as count FROM celebration_types')
    if cursor.fetchone()['count'] == 0:
        default_types = [
            'Wedding', 'Birthday', 'Anniversary', 'Graduation',
            'Engagement', 'Baptism', 'Confirmation', 'Funeral',
            'Corporate Event', 'Conference', 'Product Launch',
            'Holiday Party', 'New Year', 'Christmas', 'Eid Celebration',
            'Cultural Ceremony', 'Traditional Marriage', 'Naming Ceremony',
            'Housewarming', 'Retirement Party', 'Other'
        ]
        for ctype in default_types:
            cursor.execute('INSERT INTO celebration_types (name) VALUES (?)', (ctype,))

    # Migration: add new columns to existing bookings table if they don't exist
    new_columns = [
        ('event_start_date', 'TEXT'),
        ('event_end_date', 'TEXT'),
        ('approval_status', "TEXT DEFAULT 'not_requested'"),
        ('payout_status', "TEXT DEFAULT 'not_started'"),
        ('rejection_reason', 'TEXT'),
        ('approved_at', 'TIMESTAMP'),
        ('payout_at', 'TIMESTAMP'),
        ('celebration_type', 'TEXT'),
        ('celebration_title', 'TEXT'),
        ('venue_location', 'TEXT'),
        ('start_time', 'TEXT'),
        ('end_time', 'TEXT'),
        ('attendees_count', 'INTEGER'),
        ('discount_percentage', 'REAL DEFAULT 0'),
        ('discount_amount', 'REAL DEFAULT 0'),
        ('is_multi_booking', 'INTEGER DEFAULT 0'),
        ('multi_booking_group_id', 'INTEGER'),
        ('billable_days', 'INTEGER NOT NULL DEFAULT 1'),
    ]

    # Get existing columns
    cursor.execute('PRAGMA table_info(bookings)')
    existing_columns = [row[1] for row in cursor.fetchall()]

    for col_name, col_type in new_columns:
        if col_name not in existing_columns:
            try:
                cursor.execute(f'ALTER TABLE bookings ADD COLUMN {col_name} {col_type}')
            except Exception:
                pass  # Column may already exist from a concurrent migration

    conn.commit()
    conn.close()


def ensure_book_db_initialized():
    """Call this once at app startup to initialize the booking database.
    Do NOT call at import time — it causes database locks with Flask debug mode."""
    init_book_db()
    sync_users_to_book_db()


def record_mpesa_stk_request(booking_id, amount, payment_result):
    """Persist Daraja's request IDs so its later STK callback maps to one booking."""
    checkout_request_id = payment_result.get('checkout_request_id')
    merchant_request_id = payment_result.get('merchant_request_id')
    if not checkout_request_id or not merchant_request_id:
        return False

    conn = None
    try:
        expected_amount = int(amount)
        conn = get_book_db()
        conn.execute('''
            INSERT INTO mpesa_stk_requests (
                checkout_request_id, merchant_request_id, booking_id, expected_amount
            ) VALUES (?, ?, ?, ?)
        ''', (str(checkout_request_id), str(merchant_request_id), booking_id, expected_amount))
        conn.commit()
        return True
    except Exception as e:
        print(f'[M-Pesa STK] Could not record payment request for booking {booking_id}: {e}')
        return False
    finally:
        if conn:
            conn.close()


def public_mpesa_result(payment_result):
    """Hide provider request IDs; only the server needs them to match callbacks."""
    private_fields = {'checkout_request_id', 'merchant_request_id'}
    return {key: value for key, value in payment_result.items() if key not in private_fields}


def initiate_booking_payout(booking_id, requester_id=None, scheduled=False):
    """Start one provider payout and wait for its correlated M-Pesa result callback."""
    conn = get_book_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        booking = conn.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,)).fetchone()
        if not booking:
            conn.rollback()
            return {'success': False, 'message': 'Booking not found'}, 404

        if not scheduled and booking['booked_id'] != requester_id:
            conn.rollback()
            return {'success': False, 'message': 'Only the booked provider can request this payout'}, 403

        if booking['approval_status'] != 'approved':
            conn.rollback()
            return {'success': False, 'message': 'Service must be approved before payout'}, 400

        if booking['payout_status'] == 'paid':
            conn.rollback()
            return {'success': False, 'message': 'Payout already confirmed'}, 409

        if booking['payout_status'] in ('initiating', 'processing', 'payout_review'):
            conn.rollback()
            return {'success': False, 'message': 'A payout is already in progress or needs review'}, 409

        eligible_statuses = ('scheduled_for_event', 'waiting_payout') if scheduled else (
            'pending_retry', 'payout_failed'
        )
        if booking['payout_status'] not in eligible_statuses:
            conn.rollback()
            return {'success': False, 'message': 'Payout is not ready'}, 400

        main_conn = main_db.get_db()
        try:
            provider = main_conn.execute(
                'SELECT phone FROM users WHERE id = ?', (booking['booked_id'],)
            ).fetchone()
        finally:
            main_conn.close()

        provider_phone = provider['phone'] if provider and provider['phone'] else ''
        if not provider_phone:
            conn.rollback()
            return {'success': False, 'message': 'The provider has no payout phone number'}, 400

        payout_amount = int(get_booking_payout_amount(booking))
        if payout_amount <= 0:
            conn.rollback()
            return {'success': False, 'message': 'Payout amount must be greater than zero'}, 400

        payout_id = uuid.uuid4().hex
        conn.execute('''
            INSERT INTO mpesa_b2c_payouts (
                payout_id, booking_id, expected_amount, recipient_phone, status
            ) VALUES (?, ?, ?, ?, 'initiating')
        ''', (payout_id, booking_id, payout_amount, provider_phone))
        state_update = conn.execute('''
            UPDATE bookings SET payout_status = 'initiating'
            WHERE id = ? AND payout_status = ?
        ''', (booking_id, booking['payout_status']))
        if state_update.rowcount != 1:
            conn.rollback()
            return {'success': False, 'message': 'Payout state changed; refresh and try again'}, 409
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    celebration_title = booking['celebration_title'] or 'booking'
    try:
        payment_result = mpesa_module.initiate_b2c_payout(
            recipient_phone=provider_phone,
            amount=payout_amount,
            occasion=f'Service payout for {celebration_title}',
        )
    except Exception:
        payment_result = {
            'success': False,
            'uncertain': True,
            'message': 'M-Pesa payout status is uncertain. Check the transaction status before retrying.',
        }

    has_request_ids = bool(
        payment_result.get('conversation_id') and payment_result.get('originator_conversation_id')
    )
    if payment_result.get('success') and has_request_ids:
        conn = get_book_db()
        try:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('''
                UPDATE mpesa_b2c_payouts
                SET conversation_id = ?, originator_conversation_id = ?, status = 'processing',
                    updated_at = CURRENT_TIMESTAMP
                WHERE payout_id = ? AND status = 'initiating'
            ''', (
                str(payment_result['conversation_id']),
                str(payment_result['originator_conversation_id']),
                payout_id,
            ))
            conn.execute('''
                UPDATE bookings SET payout_status = 'processing'
                WHERE id = ? AND payout_status = 'initiating'
            ''', (booking_id,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return {
            'success': True,
            'message': 'M-Pesa accepted the payout request; awaiting Safaricom confirmation.',
            'payout_status': 'processing',
            'payout_amount': payout_amount,
        }, 202

    uncertain = bool(payment_result.get('uncertain'))
    next_status = 'payout_review' if uncertain or payment_result.get('success') else 'pending_retry'
    payout_record_status = 'uncertain' if next_status == 'payout_review' else 'request_failed'
    conn = get_book_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('''
            UPDATE mpesa_b2c_payouts
            SET status = ?, result_description = ?, updated_at = CURRENT_TIMESTAMP
            WHERE payout_id = ? AND status = 'initiating'
        ''', (payout_record_status, str(payment_result.get('message', 'Payout request was not accepted')), payout_id))
        conn.execute('''
            UPDATE bookings SET payout_status = ?
            WHERE id = ? AND payout_status = 'initiating'
        ''', (next_status, booking_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return {
        'success': False,
        'message': payment_result.get('message', 'M-Pesa did not accept the payout request.'),
        'payout_status': next_status,
    }, 502 if next_status == 'payout_review' else 503


def mark_stale_payouts_for_review(stale_after_minutes=15):
    """Move unresolved requests to manual review without risking an automatic duplicate."""
    try:
        stale_after_minutes = max(1, int(stale_after_minutes))
    except (TypeError, ValueError):
        stale_after_minutes = 15

    conn = get_book_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        stale_payouts = conn.execute('''
            SELECT payout_id, booking_id
            FROM mpesa_b2c_payouts
            WHERE status IN ('initiating', 'processing')
              AND created_at <= datetime('now', ?)
        ''', (f'-{stale_after_minutes} minutes',)).fetchall()

        for payout in stale_payouts:
            conn.execute('''
                UPDATE mpesa_b2c_payouts
                SET status = 'timeout',
                    result_description = 'No final Safaricom callback received; manual review required',
                    updated_at = CURRENT_TIMESTAMP
                WHERE payout_id = ? AND status IN ('initiating', 'processing')
            ''', (payout['payout_id'],))
            conn.execute('''
                UPDATE bookings SET payout_status = 'payout_review'
                WHERE id = ? AND payout_status IN ('initiating', 'processing')
            ''', (payout['booking_id'],))

        conn.commit()
        return len(stale_payouts)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def can_book(booker_id, booked_id, booked_role):
    """
    Check if a user can book a person.
    Rules:
    - A user cannot book themselves.
    - Clients are unbookable — no one can book a client.
    - A provider (DJ, photographer, caterer, venue, tent) cannot book their own role.
    - A user cannot book the same person nor the same role if they already have an active booking.
    Returns (allowed, reason)
    """
    if booker_id == booked_id:
        return False, "You cannot book yourself"

    # Get the booker's role from the main database
    booker_role = 'client'
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT role FROM users WHERE id = ?', (booker_id,))
        booker_user_row = main_cursor.fetchone()
        main_conn.close()
        if booker_user_row:
            booker_role = booker_user_row['role']
    except Exception:
        pass

    # Clients are unbookable — no one can book a client
    if booked_role == 'client':
        return False, "You cannot book a client"

    # A provider cannot book their own role (e.g., DJ cannot book DJ)
    provider_roles = ['dj', 'photographer', 'caterer', 'venue', 'event', 'tent', 'tents']
    role_display_map = {'dj': 'DJ', 'photographer': 'Photographer', 'caterer': 'Caterer', 'venue': 'Venue', 'event': 'Venue', 'tent': 'Tent', 'tents': 'Tent'}
    booker_canonical_role = CANONICAL_PROVIDER_ROLES.get(booker_role, booker_role)
    booked_canonical_role = CANONICAL_PROVIDER_ROLES.get(booked_role, booked_role)
    if booker_role in provider_roles and booked_canonical_role == booker_canonical_role:
        role_display = role_display_map.get(booker_role, booker_role.capitalize())
        return False, f"You cannot book another {role_display}"

    conn = get_book_db()
    cursor = conn.cursor()

    # Check if this exact person is already booked by this user with an active status
    cursor.execute('''
        SELECT id FROM bookings
        WHERE booker_id = ? AND booked_id = ? AND status IN ('pending', 'accepted')
    ''', (booker_id, booked_id))

    if cursor.fetchone():
        conn.close()
        return False, "You have already booked this person"

    # Check if this user has already booked someone with the same role with an active status
    cursor.execute('''
        SELECT booked_role FROM bookings
        WHERE booker_id = ? AND status IN ('pending', 'accepted')
    ''', (booker_id,))

    if any(CANONICAL_PROVIDER_ROLES.get(row['booked_role'], row['booked_role']) == booked_canonical_role
           for row in cursor.fetchall()):
        conn.close()
        return False, "You have already booked someone with this role"

    conn.close()
    return True, ""


def get_bookable_profiles(exclude_user_id=None, exclude_role=None):
    """
    Get all bookable profiles from curyent.db.
    Returns a list of profiles with user info and daily rates.
    If exclude_user_id is provided, that user will not appear in the list.
    If exclude_role is provided, that role will not appear in the list (used when a provider cannot book their own role).
    """
    profiles = []
    main_conn = main_db.get_db()
    main_cursor = main_conn.cursor()

    # DJs — exclude if the booker is a DJ
    if exclude_role != 'dj':
        main_cursor.execute('''
            SELECT u.id, u.username, u.role, u.phone, u.location, u.profile_image, de.total_per_event as daily_rate, 'dj_equipment' as profile_table
            FROM users u
            JOIN dj_equipment de ON u.id = de.user_id
            WHERE u.role = 'dj' AND u.id != ?
        ''', (exclude_user_id,))
        for row in main_cursor.fetchall():
            profiles.append(dict(row))

    # Venues — exclude if the booker is a venue
    if exclude_role not in ('venue', 'event'):
        main_cursor.execute('''
            SELECT u.id, u.username, u.role, u.phone, u.location, u.profile_image, ev.daily_rate, 'event_venues' as profile_table
            FROM users u
            JOIN event_venues ev ON u.id = ev.user_id
            WHERE u.role IN ('venue', 'event') AND u.id != ?
        ''', (exclude_user_id,))
        for row in main_cursor.fetchall():
            profiles.append(dict(row))

    # Photographers — exclude if the booker is a photographer
    if exclude_role != 'photographer':
        main_cursor.execute('''
            SELECT u.id, u.username, u.role, u.phone, u.location, u.profile_image, p.daily_rate, 'photographer_profiles' as profile_table
            FROM users u
            JOIN photographer_profiles p ON u.id = p.user_id
            WHERE u.role = 'photographer' AND u.id != ?
        ''', (exclude_user_id,))
        for row in main_cursor.fetchall():
            profiles.append(dict(row))

    # Tents — exclude if the booker is a tent
    if exclude_role not in ('tent', 'tents'):
        main_cursor.execute('''
            SELECT u.id, u.username, u.role, u.phone, u.location, u.profile_image,
                   (t.daily_rate * t.total_tents) AS daily_rate, 'tent_inventory' as profile_table
            FROM users u
            JOIN tent_inventory t ON u.id = t.user_id
            WHERE u.role IN ('tent', 'tents') AND u.id != ?
              AND t.daily_rate > 0 AND t.total_tents > 0
        ''', (exclude_user_id,))
        for row in main_cursor.fetchall():
            profiles.append(dict(row))

    # Caterers — exclude if the booker is a caterer
    if exclude_role != 'caterer':
        main_cursor.execute('''
            SELECT u.id, u.username, u.role, u.phone, u.location, u.profile_image, c.daily_rate, 'caterer_profiles' as profile_table
            FROM users u
            JOIN caterer_profiles c ON u.id = c.user_id
            WHERE u.role = 'caterer' AND u.id != ?
        ''', (exclude_user_id,))
        for row in main_cursor.fetchall():
            profiles.append(dict(row))

    main_conn.close()
    return profiles


def get_user_bookings(user_id):
    """Get all bookings made by a user (as booker)."""
    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT b.*, bu.username as booked_username, bu.role as booked_role_display
        FROM bookings b
        JOIN users bu ON b.booked_id = bu.id
        WHERE b.booker_id = ?
        ORDER BY b.created_at DESC
    ''', (user_id,))
    bookings = [dict(row) for row in cursor.fetchall()]
    for booking in bookings:
        booking['payout_amount'] = get_booking_payout_amount(booking)
        add_booking_price_breakdown(booking)
    conn.close()
    return bookings


def get_received_bookings(user_id):
    """Get all bookings received by a user (where they are the booked person)."""
    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT b.*, bu.username as booker_username
        FROM bookings b
        JOIN users bu ON b.booker_id = bu.id
        WHERE b.booked_id = ?
        ORDER BY b.created_at DESC
    ''', (user_id,))
    bookings = [dict(row) for row in cursor.fetchall()]
    for booking in bookings:
        booking['payout_amount'] = get_booking_payout_amount(booking)
        add_booking_price_breakdown(booking)
    conn.close()
    return bookings


# =========================
# Routes
# =========================

@book_bp.route('/bookings')
def booking_page():
    """Render the booking page."""
    user_id = session.get('user_id')
    if not user_id:
        provider_id = request.args.get('provider_id')
        return render_template('book/booking.html', profiles=[], my_bookings=[], received_bookings=[], error="Please log in to view bookings", provider=None, user_id=None)

    # Get the user's role to filter out their own role from bookable profiles
    user_role = 'client'
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT role FROM users WHERE id = ?', (user_id,))
        user_row = main_cursor.fetchone()
        main_conn.close()
        if user_row:
            user_role = user_row['role']
    except Exception:
        pass

    # Providers cannot book their own role, so exclude it from the profiles list
    exclude_role = user_role if user_role in ['dj', 'photographer', 'caterer', 'venue', 'event', 'tent', 'tents'] else None
    profiles = get_bookable_profiles(exclude_user_id=user_id, exclude_role=exclude_role)
    my_bookings = get_user_bookings(user_id)
    received_bookings = get_received_bookings(user_id)

    # Check if a specific provider is requested from the home page
    provider = None
    provider_id = request.args.get('provider_id', type=int)
    if provider_id and str(provider_id) != str(user_id):
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT id, username, role, location, profile_image, phone FROM users WHERE id = ?', (provider_id,))
        user = main_cursor.fetchone()
        if user:
            user_dict = dict(user)
            role = user_dict['role']
            main_conn.close()
            provider_rate = get_provider_rate(provider_id, role)
            if provider_rate is not None:
                user_dict['daily_rate'] = float(provider_rate)
                provider = user_dict

    return render_template('book/booking.html',
                           profiles=profiles,
                           my_bookings=my_bookings,
                           received_bookings=received_bookings,
                           user_id=user_id,
                           provider=provider)


@book_bp.route('/api/book', methods=['POST'])
def create_booking():
    """Create a new booking with event dates and celebration details."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid booking details.'}), 400
    try:
        booked_id = int(data.get('booked_id'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'Select a valid provider.'}), 400
    booked_role = str(data.get('booked_role') or '').strip().lower()
    event_start_date = str(data.get('event_start_date') or '').strip()
    event_end_date = str(data.get('event_end_date') or '').strip() or None

    # Celebration details
    celebration_type = str(data.get('celebration_type') or '').strip()
    celebration_title = str(data.get('celebration_title') or '').strip()
    venue_location = str(data.get('venue_location') or '').strip()
    start_time = str(data.get('start_time') or '').strip()
    end_time = str(data.get('end_time') or '').strip()
    attendees_count = data.get('attendees_count')

    if not booked_id or not booked_role:
        return jsonify({'success': False, 'message': 'Missing required fields'}), 400

    if not event_start_date:
        return jsonify({'success': False, 'message': 'Event start date is required'}), 400

    provider_rate = get_provider_rate(booked_id, booked_role)
    if provider_rate is None:
        return jsonify({'success': False, 'message': 'This provider or their saved rate is unavailable.'}), 404

    if not celebration_type:
        return jsonify({'success': False, 'message': 'Celebration type is required'}), 400

    if not celebration_title:
        return jsonify({'success': False, 'message': 'Celebration title is required'}), 400

    if not venue_location:
        return jsonify({'success': False, 'message': 'Venue location is required'}), 400

    if not start_time or not end_time:
        return jsonify({'success': False, 'message': 'Event start and end time are required'}), 400

    try:
        attendees_count = int(attendees_count)
    except (TypeError, ValueError):
        attendees_count = 0
    if attendees_count <= 0:
        return jsonify({'success': False, 'message': 'Number of attendees is required'}), 400

    try:
        billable_days = get_billable_days(
            booked_role, event_start_date, event_end_date, start_time, end_time
        )
    except ValueError as error:
        return jsonify({'success': False, 'message': str(error)}), 400

    # Check booking constraints
    allowed, reason = can_book(user_id, booked_id, booked_role)
    if not allowed:
        return jsonify({'success': False, 'message': reason}), 400

    # The booking keeps the profile's unit rate, while charges and payouts use billable days.
    daily_rate = float(provider_rate)
    provider_service_total = provider_rate * billable_days
    provider_payout = round_kes(provider_service_total)
    original_total = float(calculate_booking_total(provider_payout))
    charging_fee = float(Decimal(str(original_total)) - provider_payout)

    # Check if the booker is a service provider (DJ, venue, photographer, tent, caterer)
    # Providers get 5% off when they book any other role
    booker_role = 'client'
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT role FROM users WHERE id = ?', (user_id,))
        booker_user_row = main_cursor.fetchone()
        main_conn.close()
        if booker_user_row:
            booker_role = booker_user_row['role']
    except Exception:
        pass

    is_provider = (booker_role != 'client')

    # Check loyalty discount: 5% off on every 5th booking (5th, 10th, 15th, ...)
    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT COUNT(*) as count FROM bookings WHERE booker_id = ?', (user_id,))
    previous_bookings = cursor.fetchone()['count']
    current_booking_number = previous_bookings + 1  # This booking will be the Nth
    is_fifth_booking = (current_booking_number % 5 == 0)

    discount_percentage = 0.0
    discount_amount = 0.0
    total_amount = original_total
    discount_type = ''  # Track which discount type is applied

    # Apply provider discount (5% off for service providers booking other roles)
    if is_provider:
        discount_percentage = 5.0
        discount_amount = float(round_kes(Decimal(str(original_total)) * Decimal('0.05')))
        total_amount = original_total - discount_amount
        discount_type = 'provider'

    # Apply loyalty discount (5% off on every 5th booking) if not already discounted
    if is_fifth_booking and not is_provider:
        discount_percentage = 5.0
        discount_amount = float(round_kes(Decimal(str(original_total)) * Decimal('0.05')))
        total_amount = original_total - discount_amount
        discount_type = 'loyalty'
    elif is_fifth_booking and is_provider:
        # Both provider and 5th booking — already have 5% from provider, no double discount
        discount_type = 'provider+loyalty'

    cursor.execute('''
        INSERT INTO bookings (booker_id, booked_id, booked_role, daily_rate, billable_days, charging_fee, total_amount, status,
                              event_start_date, event_end_date, celebration_type, celebration_title,
                              venue_location, start_time, end_time, attendees_count,
                              discount_percentage, discount_amount, is_multi_booking)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (user_id, booked_id, booked_role, daily_rate, billable_days, charging_fee, total_amount,
          event_start_date, event_end_date, celebration_type, celebration_title,
          venue_location, start_time, end_time, attendees_count,
          discount_percentage, discount_amount, 0))
    conn.commit()
    booking_id = cursor.lastrowid

    # Get usernames for notifications
    booker_username = ''
    booked_username = ''
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT username FROM users WHERE id = ?', (user_id,))
        booker_user = main_cursor.fetchone()
        main_cursor.execute('SELECT username FROM users WHERE id = ?', (booked_id,))
        booked_user = main_cursor.fetchone()
        main_conn.close()
        if booker_user:
            booker_username = booker_user['username']
        if booked_user:
            booked_username = booked_user['username']
    except Exception:
        pass

    # Notify the booked provider about the new booking request
    try:
        noti_module.create_notification(
            user_id=booked_id,
            title='New booking request',
            message=f'{booker_username} has requested to book you for {celebration_title}.',
            notification_type='booking_request',
            related_item_id=booking_id,
            priority='medium',
            action_url=f'/bookings?tab=received&id={booking_id}',
            action_label='View Details'
        )
    except Exception:
        pass

    # Notify the booker that their order was sent successfully
    booker_noti_msg = f'Your booking request for {celebration_title} has been sent to {booked_username}. Awaiting {booked_username} acceptance before payment.'
    if is_provider:
        booker_noti_msg = f'Your booking request for {celebration_title} has been sent to {booked_username}! You got a 5% provider discount. Save KES {discount_amount:.0f}!'
    elif is_fifth_booking:
        booker_noti_msg = f'Your booking request for {celebration_title} has been sent to {booked_username}! You got a 5% loyalty discount (booking #{current_booking_number}). Save KES {discount_amount:.0f}!'
    elif discount_type == 'provider+loyalty':
        booker_noti_msg = f'Your booking request for {celebration_title} has been sent to {booked_username}! You got a 5% provider discount. Save KES {discount_amount:.0f}!'

    try:
        noti_module.create_notification(
            user_id=user_id,
            title='Order placed',
            message=booker_noti_msg,
            notification_type='booking_request',
            related_item_id=booking_id,
            priority='low',
            action_url=f'/bookings?tab=my&id={booking_id}',
            action_label='View Bookings'
        )
    except Exception:
        pass

    conn.close()

    response_data = {
        'success': True,
        'message': f'Booking request sent to {booked_username} — awaiting acceptance',
        'booking_id': booking_id,
        'total_amount': total_amount,
        'charging_fee': charging_fee,
        'is_provider': is_provider,
        'discount_percentage': discount_percentage,
        'discount_amount': discount_amount,
        'original_total': original_total
    }
    if is_provider:
        response_data['message'] = f'Booking sent! You got a 5% provider discount. Save KES {discount_amount:.0f}!'
    elif is_fifth_booking:
        response_data['message'] = f'Booking sent! You got a 5% loyalty discount (booking #{current_booking_number}). Save KES {discount_amount:.0f}!'
        response_data['is_fifth_booking'] = True

    return jsonify(response_data)


@book_bp.route('/api/book/loyalty-check', methods=['GET'])
def loyalty_check():
    """Check if the current user qualifies for any discount on their next booking."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'is_fifth_booking': False, 'booking_number': 0, 'is_provider': False}), 200

    # Check if the user is a service provider
    is_provider = False
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT role FROM users WHERE id = ?', (user_id,))
        user_row = main_cursor.fetchone()
        main_conn.close()
        if user_row and user_row['role'] != 'client':
            is_provider = True
    except Exception:
        pass

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT COUNT(*) as count FROM bookings WHERE booker_id = ?', (user_id,))
    previous_bookings = cursor.fetchone()['count']
    current_booking_number = previous_bookings + 1
    conn.close()

    is_fifth = (current_booking_number % 5 == 0)
    return jsonify({
        'is_fifth_booking': is_fifth,
        'booking_number': current_booking_number,
        'is_provider': is_provider
    }), 200


@book_bp.route('/api/book/multi', methods=['POST'])
def create_multi_booking():
    """
    Create multiple bookings at once for different roles.
    If 2 or more different roles are booked, apply a 10% discount on each booking's total.
    Request body: {
        "providers": [
            {"booked_id": 1, "booked_role": "dj", "daily_rate": 5000},
            {"booked_id": 2, "booked_role": "photographer", "daily_rate": 3000},
            ...
        ],
        "event_start_date": "2025-12-25",
        "event_end_date": "2025-12-25",
        "celebration_type": "Wedding",
        "celebration_title": "John & Jane's Wedding",
        "venue_location": "Nairobi",
        "start_time": "10:00",
        "end_time": "22:00",
        "attendees_count": 150
    }
    """
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid booking details.'}), 400
    providers = data.get('providers', [])
    if not isinstance(providers, list):
        return jsonify({'success': False, 'message': 'Select valid providers.'}), 400
    
    if not providers or len(providers) < 2:
        return jsonify({'success': False, 'message': 'Select at least 2 people for a multi-booking discount'}), 400

    # Event details
    event_start_date = str(data.get('event_start_date') or '').strip()
    event_end_date = str(data.get('event_end_date') or '').strip() or None
    celebration_type = str(data.get('celebration_type') or '').strip()
    celebration_title = str(data.get('celebration_title') or '').strip()
    venue_location = str(data.get('venue_location') or '').strip()
    start_time = str(data.get('start_time') or '').strip()
    end_time = str(data.get('end_time') or '').strip()
    attendees_count = data.get('attendees_count')

    # Validate required fields
    if not event_start_date:
        return jsonify({'success': False, 'message': 'Event start date is required'}), 400
    try:
        get_event_day_count(event_start_date, event_end_date)
    except ValueError as error:
        return jsonify({'success': False, 'message': str(error)}), 400
    if not celebration_type:
        return jsonify({'success': False, 'message': 'Celebration type is required'}), 400
    if not celebration_title:
        return jsonify({'success': False, 'message': 'Celebration title is required'}), 400
    if not venue_location:
        return jsonify({'success': False, 'message': 'Venue location is required'}), 400
    if not start_time or not end_time:
        return jsonify({'success': False, 'message': 'Event start and end time are required'}), 400
    try:
        attendees_count = int(attendees_count)
    except (TypeError, ValueError):
        attendees_count = 0
    if attendees_count <= 0:
        return jsonify({'success': False, 'message': 'Number of attendees is required'}), 400

    try:
        get_event_duration_days(event_start_date, event_end_date, start_time, end_time)
    except ValueError as error:
        return jsonify({'success': False, 'message': str(error)}), 400

    # Check for duplicate roles — each role can only be booked once
    roles = [CANONICAL_PROVIDER_ROLES.get(str(p.get('booked_role') or '').strip().lower()) for p in providers if isinstance(p, dict)]
    if len(roles) != len(providers) or any(role is None for role in roles):
        return jsonify({'success': False, 'message': 'Select valid providers.'}), 400
    if len(roles) != len(set(roles)):
        return jsonify({'success': False, 'message': 'You cannot book the same role twice'}), 400

    # Validate each provider and load authoritative rates from their saved profiles.
    validated_providers = []
    for provider in providers:
        try:
            provider_id = int(provider.get('booked_id'))
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': 'Select a valid provider.'}), 400
        booked_role = str(provider.get('booked_role') or '').strip().lower()
        provider_rate = get_provider_rate(provider_id, booked_role)
        if not provider_id or provider_rate is None:
            return jsonify({'success': False, 'message': 'Missing required fields for a provider'}), 400
        allowed, reason = can_book(user_id, provider_id, booked_role)
        if not allowed:
            return jsonify({'success': False, 'message': f"{booked_role.capitalize()}: {reason}"}), 400
        validated_providers.append({
            'booked_id': provider_id,
            'booked_role': booked_role,
            'unit_rate': provider_rate,
        })
    providers = validated_providers

    # Calculate discount: 10% off each booking when booking 2+ roles
    # Bonus: if exactly 5 roles are booked, the 5th booking gets an additional 5% discount
    base_discount_percentage = 10.0
    is_five_booking = len(providers) == 5
    fifth_bonus_discount = 5.0  # Extra 5% on the 5th booking when all 5 roles are booked

    conn = get_book_db()
    cursor = conn.cursor()

    booking_ids = []
    total_original = 0
    total_discount = 0
    total_final = 0
    fifth_booking_discount = 0  # Track the extra 5th-row discount

    # Get usernames for notifications
    booker_username = ''
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT username FROM users WHERE id = ?', (user_id,))
        booker_user = main_cursor.fetchone()
        main_conn.close()
        if booker_user:
            booker_username = booker_user['username']
    except Exception:
        pass

    for idx, p in enumerate(providers):
        daily_rate = float(p['unit_rate'])
        billable_days = get_billable_days(
            p['booked_role'], event_start_date, event_end_date, start_time, end_time
        )
        provider_service_total = p['unit_rate'] * billable_days
        provider_payout = round_kes(provider_service_total)
        original_total = float(calculate_booking_total(provider_payout))
        charging_fee = float(Decimal(str(original_total)) - provider_payout)

        # Apply base 10% discount
        discount_amount = float(round_kes(Decimal(str(original_total)) * Decimal('0.10')))

        # Apply extra 5% discount on the 5th booking (index 4) when all 5 roles are booked
        fifth_bonus = 0.0
        effective_discount_percentage = base_discount_percentage
        if is_five_booking and idx == 4:
            # Additional 5% off the already-discounted price
            fifth_bonus = float(round_kes(
                Decimal(str(original_total - discount_amount)) * Decimal('0.05')
            ))
            discount_amount += fifth_bonus
            effective_discount_percentage = base_discount_percentage + 5.0

        final_total = original_total - discount_amount

        total_original += original_total
        total_discount += discount_amount
        total_final += final_total
        if idx == 4 and is_five_booking:
            fifth_booking_discount = fifth_bonus

        # 19 columns: booker_id, booked_id, booked_role, daily_rate, billable_days, charging_fee, total_amount, status,
        # event_start_date, event_end_date, celebration_type, celebration_title, venue_location,
        # start_time, end_time, attendees_count, discount_percentage, discount_amount, is_multi_booking
        cursor.execute('''
            INSERT INTO bookings (
                booker_id, booked_id, booked_role, daily_rate, billable_days, charging_fee, total_amount, status,
                event_start_date, event_end_date, celebration_type, celebration_title,
                venue_location, start_time, end_time, attendees_count,
                discount_percentage, discount_amount, is_multi_booking
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
        ''', (
            user_id,                          # booker_id
            p['booked_id'],                   # booked_id
            p['booked_role'],                 # booked_role
            daily_rate,                       # daily_rate
            billable_days,                    # billable_days
            charging_fee,                     # charging_fee
            final_total,                      # total_amount
            event_start_date,                 # event_start_date
            event_end_date,                   # event_end_date
            celebration_type,                 # celebration_type
            celebration_title,                # celebration_title
            venue_location,                   # venue_location
            start_time,                       # start_time
            end_time,                         # end_time
            int(attendees_count),             # attendees_count
            effective_discount_percentage,    # discount_percentage
            discount_amount,                  # discount_amount
            1                                 # is_multi_booking
        ))
        booking_ids.append(cursor.lastrowid)

        # Notify the booked provider
        booked_username = ''
        try:
            main_conn = main_db.get_db()
            main_cursor = main_conn.cursor()
            main_cursor.execute('SELECT username FROM users WHERE id = ?', (p['booked_id'],))
            booked_user = main_cursor.fetchone()
            main_conn.close()
            if booked_user:
                booked_username = booked_user['username']
        except Exception:
            pass

        # Build notification message with appropriate discount info
        if is_five_booking and idx == 4:
            noti_message = f'{booker_username} has requested to book you ({p["booked_role"].capitalize()}) for {celebration_title} as part of a full 5-role booking! You get a 10% + 5% bonus discount!'
        else:
            noti_message = f'{booker_username} has requested to book you ({p["booked_role"].capitalize()}) for {celebration_title} as part of a multi-booking. You get a 10% discount bundle!'

        try:
            noti_module.create_notification(
                user_id=p['booked_id'],
                title='New multi-booking request',
                message=noti_message,
                notification_type='booking_request',
                related_item_id=booking_ids[-1],
                priority='medium',
                action_url=f'/bookings?tab=received&id={booking_ids[-1]}',
                action_label='View Details'
            )
        except Exception:
            pass

    conn.commit()
    conn.close()

    # Notify the booker
    if is_five_booking:
        noti_msg = f'Your booking request for {celebration_title} has been sent to all 5 people with a 10% discount + 5% bonus on the 5th! Original: KES {total_original:.0f}, You save: KES {total_discount:.0f}, Total: KES {total_final:.0f}'
    else:
        noti_msg = f'Your booking request for {celebration_title} has been sent to {len(providers)} people with a 10% discount! Original: KES {total_original:.0f}, You save: KES {total_discount:.0f}, Total: KES {total_final:.0f}'

    try:
        noti_module.create_notification(
            user_id=user_id,
            title='Multi-booking placed',
            message=noti_msg,
            notification_type='booking_request',
            related_item_id=booking_ids[0],
            priority='low',
            action_url=f'/bookings?tab=my',
            action_label='View Bookings'
        )
    except Exception:
        pass

    response_data = {
        'success': True,
        'booking_ids': booking_ids,
        'total_original': total_original,
        'discount_amount': total_discount,
        'total_final': total_final,
        'discount_percentage': base_discount_percentage
    }
    if is_five_booking:
        response_data['message'] = f'Multi-booking request sent to all 5 people with 10% + 5% bonus discount!'
        response_data['fifth_booking_discount'] = fifth_booking_discount
        response_data['is_five_booking'] = True
    else:
        response_data['message'] = f'Multi-booking request sent to {len(providers)} people with 10% discount!'

    return jsonify(response_data)


@book_bp.route('/api/celebration-types', methods=['GET'])
def get_celebration_types():
    """Get all celebration types."""
    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id, name FROM celebration_types ORDER BY name')
    types = [{'id': row['id'], 'name': row['name']} for row in cursor.fetchall()]
    conn.close()
    return jsonify({'success': True, 'types': types})


@book_bp.route('/api/celebration-types', methods=['POST'])
def add_celebration_type():
    """Add a new celebration type to the shared list."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    data = request.get_json()
    name = data.get('name', '').strip()

    if not name:
        return jsonify({'success': False, 'message': 'Celebration type name is required'}), 400

    if len(name) > 100:
        return jsonify({'success': False, 'message': 'Name is too long (max 100 characters)'}), 400

    conn = get_book_db()
    cursor = conn.cursor()

    # Check if type already exists
    cursor.execute('SELECT id FROM celebration_types WHERE name = ?', (name,))
    if cursor.fetchone():
        conn.close()
        return jsonify({'success': False, 'message': 'This celebration type already exists'}), 400

    cursor.execute('INSERT INTO celebration_types (name) VALUES (?)', (name,))
    conn.commit()
    type_id = cursor.lastrowid
    conn.close()

    return jsonify({
        'success': True,
        'message': 'Celebration type added successfully',
        'type_id': type_id,
        'name': name
    })


@book_bp.route('/api/booking/accept/<int:booking_id>', methods=['POST'])
def accept_booking(booking_id):
    """Accept a booking request (only the booked user can accept)."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    if booking['booked_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'You are not authorized to accept this booking'}), 403

    if booking['status'] != 'pending':
        conn.close()
        return jsonify({'success': False, 'message': 'This booking is no longer pending'}), 400

    # Get booker's username for notifications
    booker_username = ''
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT username FROM users WHERE id = ?', (booking['booker_id'],))
        booker_row = main_cursor.fetchone()
        main_conn.close()
        if booker_row:
            booker_username = booker_row['username']
    except Exception:
        pass

    cursor.execute('UPDATE bookings SET status = ? WHERE id = ?', ('accepted', booking_id))
    conn.commit()
    booker_id = booking['booker_id']
    conn.close()

    # Notify the booker that their booking was accepted
    try:
        noti_module.create_notification(
            user_id=booker_id,
            title='Booking accepted',
            message=f'{session.get("username", "The provider")} has accepted your booking for {booking["celebration_title"] or "the event"}. Payment is now required.',
            notification_type='booking_accepted',
            related_item_id=booking_id,
            priority='medium',
            action_url=f'/bookings?tab=my&id={booking_id}',
            action_label='View Details'
        )
    except Exception:
        pass

    # Get booker's phone number for M-Pesa STK Push (only after acceptance)
    booker_phone = ''
    try:
        main_conn2 = main_db.get_db()
        main_cursor2 = main_conn2.cursor()
        main_cursor2.execute('SELECT phone FROM users WHERE id = ?', (booker_id,))
        booker_row = main_cursor2.fetchone()
        main_conn2.close()
        if booker_row:
            booker_phone = booker_row['phone'] or ''
    except Exception:
        pass

    # Initiate M-Pesa STK Push for payment (only after provider accepts)
    mpesa_result = {'success': True, 'message': 'Payment not initiated', 'simulated': True}
    if booker_phone:
        mpesa_result = mpesa_module.initiate_stk_push(
            phone_number=booker_phone,
            amount=booking['total_amount'],
            account_reference=f'CURYENT-{booking_id}',
            transaction_desc=f'Booking for {booking["celebration_title"]}',
            booking_id=booking_id
        )
        if mpesa_result.get('success') and not mpesa_result.get('simulated'):
            record_mpesa_stk_request(booking_id, booking['total_amount'], mpesa_result)

    return jsonify({
        'success': True,
        'message': 'Booking accepted successfully — payment prompt sent to ' + booker_username,
        'payment': public_mpesa_result(mpesa_result)
    })


@book_bp.route('/api/booking/<int:booking_id>/initiate-payment', methods=['POST'])
def initiate_payment(booking_id):
    """Initiate M-Pesa payment for an accepted booking (only the booker can trigger)."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    if booking['booker_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'You are not authorized to pay for this booking'}), 403

    if booking['status'] == 'paid':
        conn.close()
        return jsonify({'success': False, 'message': 'This booking is already paid'}), 400

    if booking['status'] not in ('pending', 'accepted'):
        conn.close()
        return jsonify({'success': False, 'message': 'Payment can only be initiated for pending or accepted bookings'}), 400

    conn.close()

    # Get booker's phone number
    booker_phone = ''
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT phone FROM users WHERE id = ?', (user_id,))
        booker_row = main_cursor.fetchone()
        main_conn.close()
        if booker_row:
            booker_phone = booker_row['phone'] or ''
    except Exception:
        pass

    if not booker_phone:
        return jsonify({'success': False, 'message': 'Phone number not found. Please update your profile.'}), 400

    # Initiate M-Pesa STK Push
    mpesa_result = mpesa_module.initiate_stk_push(
        phone_number=booker_phone,
        amount=booking['total_amount'],
        account_reference=f'CURYENT-{booking_id}',
        transaction_desc=f'Booking for {booking["celebration_title"]}',
        booking_id=booking_id
    )

    if mpesa_result.get('success') and not mpesa_result.get('simulated'):
        if not record_mpesa_stk_request(booking_id, booking['total_amount'], mpesa_result):
            return jsonify({
                'success': False,
                'message': 'M-Pesa accepted the payment request, but CURYENT could not record it. Contact support before trying again.',
                'payment': public_mpesa_result(mpesa_result),
            }), 503

    if mpesa_result.get('success'):
        return jsonify({
            'success': True,
            'message': 'Payment request sent to your phone. Please enter your M-Pesa PIN.',
            'payment': public_mpesa_result(mpesa_result)
        })
    else:
        return jsonify({
            'success': False,
            'message': mpesa_result.get('message', 'Payment initiation failed')
        }), 400


@book_bp.route('/api/booking/decline/<int:booking_id>', methods=['POST'])
def decline_booking(booking_id):
    """Decline a booking request (only the booked user can decline)."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    if booking['booked_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'You are not authorized to decline this booking'}), 403

    if booking['status'] != 'pending':
        conn.close()
        return jsonify({'success': False, 'message': 'This booking is no longer pending'}), 400

    cursor.execute('UPDATE bookings SET status = ? WHERE id = ?', ('declined', booking_id))
    conn.commit()
    booker_id = booking['booker_id']
    conn.close()

    # Notify the booker that their booking was declined
    try:
        noti_module.create_notification(
            user_id=booker_id,
            title='Booking declined',
            message=f'Your booking request for {booking["celebration_title"]} has been declined.',
            notification_type='booking_declined',
            related_item_id=booking_id,
            priority='medium',
            action_url=f'/bookings?tab=my&id={booking_id}',
            action_label='View Details'
        )
    except Exception:
        pass

    return jsonify({'success': True, 'message': 'Booking declined'})


@book_bp.route('/api/booking/cancel/<int:booking_id>', methods=['POST'])
def cancel_booking(booking_id):
    """Cancel a booking (only the booker can cancel their own booking)."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    if booking['booker_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'You are not authorized to cancel this booking'}), 403

    if booking['status'] == 'cancelled':
        conn.close()
        return jsonify({'success': False, 'message': 'This booking is already cancelled'}), 400

    cursor.execute('UPDATE bookings SET status = ? WHERE id = ?', ('cancelled', booking_id))
    conn.commit()
    booked_id = booking['booked_id']
    conn.close()

    # Notify the provider that the booking was cancelled
    try:
        noti_module.create_notification(
            user_id=booked_id,
            title='Booking cancelled',
            message=f'A booking for {booking["celebration_title"]} has been cancelled.',
            notification_type='booking_cancelled',
            related_item_id=booking_id,
            priority='low',
            action_url=f'/bookings?tab=received&id={booking_id}',
            action_label='View Details'
        )
    except Exception:
        pass

    return jsonify({'success': True, 'message': 'Booking cancelled successfully'})


# =========================
# Service Approval & Payout
# =========================

def send_service_delivery_check_notification(booking):
    """
    Send a notification to the BOOKER asking if the provider delivered the service.
    This is triggered 30 minutes after the celebration start time.
    """
    try:
        # Get the booker's phone number
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT phone, username FROM users WHERE id = ?', (booking['booker_id'],))
        booker_row = main_cursor.fetchone()
        main_conn.close()

        if not booker_row or not booker_row['phone']:
            return {'success': False, 'message': 'No phone number found for booker'}

        phone_number = booker_row['phone']
        booker_username = booker_row['username']

        # Get provider username
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT username FROM users WHERE id = ?', (booking['booked_id'],))
        provider_row = main_cursor.fetchone()
        main_conn.close()
        provider_username = provider_row['username'] if provider_row else 'the provider'

        # Build the service delivery check message
        message_body = (
            f'CURYENT - Service Delivery Check\n\n'
            f'Hi {booker_username},\n\n'
            f'Did {provider_username} deliver the service for this booking?\n'
            f'Celebration: {booking["celebration_title"] or "Event"}\n'
            f'Event Start: {booking["event_start_date"] or "Not set"}\n'
            f'Event End: {booking["event_end_date"] or "Not set"}\n\n'
            f'Please log in to CURYENT to confirm whether {provider_username} delivered the service.\n'
            f'Your confirmation is needed to process the payment to the provider.'
        )

        # Send via unified WhatsApp helper
        import templates.account.whatsapp as whatsapp_module
        result = whatsapp_module.send_message(phone_number, message_body)

        if result['success']:
            return {'success': True, 'message': 'Service delivery check sent via WhatsApp'}
        else:
            return {'success': True, 'message': 'Service delivery check queued (delivery retry later)'}

    except Exception as e:
        print(f'[SERVICE DELIVERY CHECK] Failed to send notification: {str(e)}')
        return {'success': True, 'message': 'Service delivery check queued (delivery retry later)'}


def send_payment_approved_notification(booking):
    """
    Send a notification to the PROVIDER that the booker has completed payment.
    The provider can now wait for the event day and perform their service.
    """
    try:
        # Get the provider's phone number
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT phone, username FROM users WHERE id = ?', (booking['booked_id'],))
        provider_row = main_cursor.fetchone()
        main_conn.close()

        if not provider_row or not provider_row['phone']:
            return {'success': False, 'message': 'No phone number found for provider'}

        phone_number = provider_row['phone']
        provider_username = provider_row['username']

        # Get booker username
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT username FROM users WHERE id = ?', (booking['booker_id'],))
        booker_row = main_cursor.fetchone()
        main_conn.close()
        booker_username = booker_row['username'] if booker_row else 'the booker'

        message_body = (
            f'CURYENT - Client Payment Confirmed\n\n'
            f'Hi {provider_username},\n\n'
            f'{booker_username} has completed the client payment for your service.\n'
            f'Celebration: {booking["celebration_title"] or "Event"}\n'
            f'Event Date: {booking["event_start_date"] or "Not set"}\n'
            f'Client charge: KES {booking["total_amount"]:.0f}\n'
            f'Your provider payout: KES {get_booking_payout_amount(booking):.0f}\n\n'
            f'Please perform your service on the event day. Your payout will be processed after the booker confirms service delivery.'
        )

        # Send via unified WhatsApp helper
        import templates.account.whatsapp as whatsapp_module
        result = whatsapp_module.send_message(phone_number, message_body)

        if result['success']:
            return {'success': True, 'message': 'Payment approved notification sent via WhatsApp'}
        else:
            return {'success': True, 'message': 'Payment approved notification queued (delivery retry later)'}

    except Exception as e:
        print(f'[PAYMENT APPROVED] Failed to send notification: {str(e)}')
        return {'success': True, 'message': 'Payment approved notification queued (delivery retry later)'}


def send_payout_notification(booking):
    """Send a WhatsApp notification that payout has been processed."""
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT phone FROM users WHERE id = ?', (booking['booked_id'],))
        user_row = main_cursor.fetchone()
        main_conn.close()

        if not user_row or not user_row['phone']:
            return {'success': False, 'message': 'No phone number found'}

        phone_number = user_row['phone']

        message_body = (
            f'CURYENT - Payment Received\n\n'
            f'Your service has been approved and payment has been processed!\n'
            f'Amount: KES {get_booking_payout_amount(booking):.0f}\n'
            f'Thank you for your service on CURYENT.'
        )

        # Send via unified WhatsApp helper
        import templates.account.whatsapp as whatsapp_module
        result = whatsapp_module.send_message(phone_number, message_body)

        if result['success']:
            return {'success': True, 'message': 'Payout notification sent'}
        else:
            return {'success': True, 'message': 'Payout notification queued'}

    except Exception as e:
        print(f'[PAYOUT DEBUG] Failed to send notification: {str(e)}')
        return {'success': True, 'message': 'Payout notification queued'}


def send_rejection_notification(booking):
    """Send a WhatsApp notification asking the booked person for a rejection reason."""
    try:
        main_conn = main_db.get_db()
        main_cursor = main_conn.cursor()
        main_cursor.execute('SELECT phone FROM users WHERE id = ?', (booking['booked_id'],))
        user_row = main_cursor.fetchone()
        main_conn.close()

        if not user_row or not user_row['phone']:
            return {'success': False, 'message': 'No phone number found'}

        phone_number = user_row['phone']

        message_body = (
            f'CURYENT - Service Rejection\n\n'
            f'Your service request was not approved.\n'
            f'Please log in to CURYENT to provide a reason for the rejection.\n'
            f'This helps us improve our service quality.'
        )

        # Send via unified WhatsApp helper
        import templates.account.whatsapp as whatsapp_module
        result = whatsapp_module.send_message(phone_number, message_body)

        if result['success']:
            return {'success': True, 'message': 'Rejection notification sent'}
        else:
            return {'success': True, 'message': 'Rejection notification queued'}

    except Exception as e:
        print(f'[REJECTION DEBUG] Failed to send notification: {str(e)}')
        return {'success': True, 'message': 'Rejection notification queued'}


@book_bp.route('/api/booking/<int:booking_id>/check-service-delivery', methods=['GET'])
def check_service_delivery(booking_id):
    """
    Check if the booker should be asked to confirm service delivery.
    Returns whether 30 minutes have passed since event start time.
    """
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    if booking['booker_id'] != user_id and booking['booked_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'You are not involved in this booking'}), 403

    booking_dict = dict(booking)
    should_ask = False
    time_remaining = None

    # Check if 30 minutes have passed since event start
    if booking.get('event_start_date') and booking.get('start_time'):
        try:
            event_start = datetime.fromisoformat(booking['event_start_date'] + 'T' + booking['start_time'])
            check_time = event_start + timedelta(minutes=30)
            now = datetime.now()
            if now >= check_time:
                should_ask = True
            else:
                time_remaining = (check_time - now).total_seconds()
        except (ValueError, TypeError):
            pass
    elif booking.get('event_start_date'):
        try:
            event_start = datetime.fromisoformat(booking['event_start_date'])
            check_time = event_start + timedelta(minutes=30)
            now = datetime.now()
            if now >= check_time:
                should_ask = True
            else:
                time_remaining = (check_time - now).total_seconds()
        except (ValueError, TypeError):
            pass

    conn.close()
    return jsonify({
        'success': True,
        'booking': booking_dict,
        'should_ask_delivery': should_ask,
        'time_remaining_seconds': time_remaining
    })


@book_bp.route('/api/booking/<int:booking_id>/confirm-delivery', methods=['POST'])
def confirm_service_delivery(booking_id):
    """
    The BOOKER confirms whether the provider delivered the service.
    If confirmed (Yes), payout is scheduled for 2 hours before event end.
    If not confirmed (No), provider must give a reason.
    """
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    data = request.get_json()
    confirmed = data.get('confirmed', False)  # True = Yes delivered, False = No not delivered
    reason = data.get('reason', '').strip() if not confirmed else ''

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT b.*, bu.username as booker_username
        FROM bookings b
        JOIN users bu ON b.booker_id = bu.id
        WHERE b.id = ?
    ''', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    # Only the booker can confirm delivery
    if booking['booker_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'Only the booker can confirm service delivery'}), 403

    if booking['status'] not in ('paid', 'accepted'):
        conn.close()
        return jsonify({'success': False, 'message': 'Booking must be paid before confirming delivery'}), 400

    if booking['approval_status'] in ('approved', 'rejected'):
        conn.close()
        return jsonify({'success': False, 'message': 'Delivery already confirmed or rejected'}), 400

    now = datetime.now().isoformat()

    if confirmed:
        # Booker confirms provider delivered — schedule payout
        cursor.execute('''
            UPDATE bookings SET approval_status = ?, approved_at = ?, payout_status = ?
            WHERE id = ?
        ''', ('approved', now, 'scheduled_for_event', booking_id))

        # Update approval record if exists
        cursor.execute('''
            UPDATE service_approvals SET approved = 1, responded_at = ?
            WHERE booking_id = ?
        ''', (now, booking_id))

        conn.commit()

        # Calculate payout time (2 hours before event end)
        payout_amount = get_booking_payout_amount(booking)
        estimated_payout_time = None
        if booking['event_end_date']:
            try:
                estimated_payout_time = datetime.fromisoformat(booking['event_end_date']) - timedelta(hours=2)
            except (ValueError, TypeError):
                pass

        # Notify provider that service is confirmed and payout is scheduled
        try:
            noti_module.create_notification(
                user_id=booking['booked_id'],
                title='Service confirmed!',
                message=f'{booking["booker_username"]} confirmed you delivered the service for {booking["celebration_title"] or "the event"}. Payout of KES {payout_amount:.0f} is scheduled.',
                notification_type='event_confirmed',
                related_item_id=booking_id,
                priority='high',
                action_url=f'/bookings?tab=received&id={booking_id}',
                action_label='View Details'
            )
        except Exception:
            pass

        conn.close()

        return jsonify({
            'success': True,
            'message': 'Service confirmed! Payout will be processed 2 hours before the event end time.',
            'payout_amount': payout_amount,
            'estimated_payout_time': estimated_payout_time.strftime('%Y-%m-%d %H:%M') if estimated_payout_time else None
        })

    else:
        # Booker says provider did NOT deliver
        if not reason:
            conn.close()
            return jsonify({'success': False, 'message': 'Please provide a reason why the service was not delivered'}), 400

        cursor.execute('''
            UPDATE bookings SET approval_status = ?, rejection_reason = ?, payout_status = ?
            WHERE id = ?
        ''', ('rejected', reason, 'cancelled', booking_id))

        # Update approval record if exists
        cursor.execute('''
            UPDATE service_approvals SET approved = 0, responded_at = ?, rejection_reason = ?
            WHERE booking_id = ?
        ''', (now, reason, booking_id))

        conn.commit()

        # Notify provider that service was not confirmed
        try:
            noti_module.create_notification(
                user_id=booking['booked_id'],
                title='Service not confirmed',
                message=f'{booking["booker_username"]} indicated the service was not delivered for {booking["celebration_title"] or "the event"}. Reason: {reason}',
                notification_type='booking_cancelled',
                related_item_id=booking_id,
                priority='high',
                action_url=f'/bookings?tab=received&id={booking_id}',
                action_label='View Details'
            )
        except Exception:
            pass

        conn.close()

        return jsonify({
            'success': True,
            'message': 'Service not confirmed. Reason has been recorded.',
        })


@book_bp.route('/api/booking/scheduler/check-delivery', methods=['POST'])
def scheduler_check_delivery():
    """
    Scheduler endpoint: Check all paid bookings where event start + 30 min has passed.
    Send notifications to bookers to confirm service delivery.
    This can be called by a cron job or periodically from the frontend.
    """
    conn = get_book_db()
    cursor = conn.cursor()

    # Find bookings where:
    # - status is 'paid' (payment confirmed)
    # - approval_status is 'waiting_for_event' (not yet asked)
    # - event_start_date + start_time + 30 min has passed
    cursor.execute('''
        SELECT * FROM bookings
        WHERE status = 'paid'
        AND approval_status = 'waiting_for_event'
        AND event_start_date IS NOT NULL
    ''')
    bookings = cursor.fetchall()
    conn.close()

    notified = []
    now = datetime.now()

    for booking in bookings:
        booking_dict = dict(booking)
        event_start = None

        # Parse event start time
        if booking.get('event_start_date') and booking.get('start_time'):
            try:
                event_start = datetime.fromisoformat(booking['event_start_date'] + 'T' + booking['start_time'])
            except (ValueError, TypeError):
                pass
        elif booking.get('event_start_date'):
            try:
                event_start = datetime.fromisoformat(booking['event_start_date'])
            except (ValueError, TypeError):
                pass

        if event_start is None:
            continue

        # Check if 30 minutes have passed
        check_time = event_start + timedelta(minutes=30)
        if now >= check_time:
            # Update approval status to 'delivery_check_sent'
            conn2 = get_book_db()
            cursor2 = conn2.cursor()
            cursor2.execute('UPDATE bookings SET approval_status = ? WHERE id = ?',
                           ('delivery_check_sent', booking['id']))
            conn2.commit()
            conn2.close()

            # Send notification to the BOOKER
            try:
                # Get provider username
                main_conn = main_db.get_db()
                main_cursor = main_conn.cursor()
                main_cursor.execute('SELECT username FROM users WHERE id = ?', (booking['booked_id'],))
                provider_row = main_cursor.fetchone()
                main_conn.close()
                provider_username = provider_row['username'] if provider_row else 'the provider'

                noti_module.create_notification(
                    user_id=booking['booker_id'],
                    title='Service delivery check',
                    message=f'Did {provider_username} deliver the service for {booking["celebration_title"] or "the event"}? Please confirm to process payment.',
                    notification_type='event_reminder',
                    related_item_id=booking['id'],
                    priority='high',
                    action_url=f'/bookings?tab=my&id={booking["id"]}',
                    action_label='Confirm Delivery'
                )

                # Also send WhatsApp
                send_service_delivery_check_notification(booking_dict)
                notified.append(booking['id'])

            except Exception as e:
                print(f'[SCHEDULER] Failed to notify booker for booking {booking["id"]}: {e}')

    return jsonify({
        'success': True,
        'notified_count': len(notified),
        'booking_ids': notified
    })


@book_bp.route('/api/booking/<int:booking_id>/approve-service', methods=['POST'])
def approve_service(booking_id):
    """
    The booked person approves that they delivered the service.
    After approval, payout is scheduled for two hours before event end.
    """
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    # Only the booked person can approve
    if booking['booked_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'Only the booked person can approve service'}), 403

    if booking['approval_status'] != 'requested':
        conn.close()
        return jsonify({'success': False, 'message': 'No pending approval request'}), 400

    now = datetime.now().isoformat()
    event_end = get_event_end_datetime(booking)
    next_payout_status = 'scheduled_for_event' if event_end else 'payout_review'

    # Do not advertise a scheduled payout when its event end time is missing.
    cursor.execute('''
        UPDATE bookings SET approval_status = ?, approved_at = ?, payout_status = ?
        WHERE id = ?
    ''', ('approved', now, next_payout_status, booking_id))

    # Update approval record
    cursor.execute('''
        UPDATE service_approvals SET approved = 1, responded_at = ?
        WHERE booking_id = ?
    ''', (now, booking_id))

    conn.commit()

    # Calculate payout time (2 hours before event end)
    payout_amount = get_booking_payout_amount(booking)
    estimated_payout_time = event_end - timedelta(hours=2) if event_end else None
    message = (
        'Service approved! Payout is scheduled for 2 hours before the event end time.'
        if estimated_payout_time else
        'Service approved, but the event end date and time are missing. Payout needs manual review.'
    )

    conn.close()

    return jsonify({
        'success': True,
        'message': message,
        'payout_amount': payout_amount,
        'estimated_payout_time': estimated_payout_time.strftime('%Y-%m-%d %H:%M') if estimated_payout_time else None
    })


@book_bp.route('/api/booking/<int:booking_id>/reject-service', methods=['POST'])
def reject_service(booking_id):
    """
    The booked person rejects that they delivered the service.
    They must provide a reason for rejection.
    """
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    data = request.get_json()
    reason = data.get('reason', '').strip()

    if not reason:
        return jsonify({'success': False, 'message': 'Rejection reason is required'}), 400

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    # Only the booked person can reject
    if booking['booked_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'Only the booked person can reject service'}), 403

    if booking['approval_status'] != 'requested':
        conn.close()
        return jsonify({'success': False, 'message': 'No pending approval request'}), 400

    now = datetime.now().isoformat()

    # Update booking to rejected
    cursor.execute('''
        UPDATE bookings SET approval_status = ?, rejection_reason = ?, payout_status = ?
        WHERE id = ?
    ''', ('rejected', reason, 'cancelled', booking_id))

    # Update approval record
    cursor.execute('''
        UPDATE service_approvals SET approved = 0, responded_at = ?, rejection_reason = ?
        WHERE booking_id = ?
    ''', (now, reason, booking_id))

    conn.commit()

    # Send notification to the booker about rejection
    booking['approval_status'] = 'rejected'
    booking['rejection_reason'] = reason
    notification_result = send_rejection_notification(booking)

    conn.close()

    return jsonify({
        'success': True,
        'message': 'Service rejected. Reason has been recorded.',
        'notification': notification_result.get('message', '')
    })


@book_bp.route('/api/booking/<int:booking_id>/process-payout', methods=['POST'])
def process_payout(booking_id):
    """Allow the booked provider to request a payout after service approval."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    response, status_code = initiate_booking_payout(booking_id, requester_id=user_id)
    return jsonify(response), status_code


@book_bp.route('/api/booking/<int:booking_id>/status', methods=['GET'])
def get_booking_status(booking_id):
    """Get detailed status of a booking including approval and payout info."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'success': False, 'message': 'Please log in'}), 401

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM bookings WHERE id = ?', (booking_id,))
    booking = cursor.fetchone()

    if not booking:
        conn.close()
        return jsonify({'success': False, 'message': 'Booking not found'}), 404

    # Check if user is involved in this booking
    if booking['booker_id'] != user_id and booking['booked_id'] != user_id:
        conn.close()
        return jsonify({'success': False, 'message': 'You are not involved in this booking'}), 403

    booking_dict = dict(booking)

    # Get approval record if exists
    cursor.execute('SELECT * FROM service_approvals WHERE booking_id = ?', (booking_id,))
    approval = cursor.fetchone()
    if approval:
        booking_dict['approval_record'] = dict(approval)

    conn.close()
    return jsonify({'success': True, 'booking': booking_dict})


@book_bp.route('/api/profiles', methods=['GET'])
def list_profiles():
    """API to get all bookable profiles."""
    profiles = get_bookable_profiles()
    return jsonify({'success': True, 'profiles': profiles})


# =========================
# M-Pesa Callback Routes
# =========================

@book_bp.route('/api/mpesa/callback', methods=['POST'])
def mpesa_stk_callback():
    """Handle Daraja's STK Push callback and update its matching booking once."""
    data = request.get_json(silent=True)
    result = mpesa_module.handle_stk_callback(data)
    if not result.get('valid'):
        return jsonify({'message': result.get('message', 'Invalid STK callback')}), 400

    conn = get_book_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT * FROM mpesa_stk_requests WHERE checkout_request_id = ?
    ''', (result['checkout_request_id'],))
    payment_request = cursor.fetchone()
    if not payment_request:
        conn.close()
        print('[M-Pesa Callback] Received callback for an unknown checkout request')
        return jsonify({'message': 'Callback received'}), 200

    if payment_request['merchant_request_id'] != result['merchant_request_id']:
        conn.close()
        print('[M-Pesa Callback] Merchant request ID did not match the saved request')
        return jsonify({'message': 'Callback received'}), 200

    if not result['success']:
        cursor.execute('''
            UPDATE mpesa_stk_requests SET status = 'failed'
            WHERE checkout_request_id = ? AND status = 'pending'
        ''', (result['checkout_request_id'],))
        conn.commit()
        conn.close()
        print(f'[M-Pesa Callback] STK payment failed with result code {result["result_code"]}')
        return jsonify({'message': 'Callback received'}), 200

    try:
        decimal_amount = Decimal(str(result['amount']))
        if not decimal_amount.is_finite() or decimal_amount != decimal_amount.to_integral_value():
            raise InvalidOperation
        callback_amount = int(decimal_amount)
    except (InvalidOperation, TypeError, ValueError):
        conn.close()
        print('[M-Pesa Callback] Successful callback did not contain a valid amount')
        return jsonify({'message': 'Callback received'}), 200

    receipt_number = result.get('receipt_number')
    if not receipt_number:
        conn.close()
        print('[M-Pesa Callback] Successful callback did not contain an M-Pesa receipt')
        return jsonify({'message': 'Callback received'}), 200
    receipt_number = str(receipt_number)

    if payment_request['status'] != 'pending':
        conn.close()
        return jsonify({'message': 'Callback received'}), 200

    if callback_amount != payment_request['expected_amount']:
        cursor.execute('''
            UPDATE mpesa_stk_requests
            SET status = 'amount_mismatch', callback_amount = ?, mpesa_receipt_number = ?
            WHERE checkout_request_id = ? AND status = 'pending'
        ''', (callback_amount, str(receipt_number), result['checkout_request_id']))
        conn.commit()
        conn.close()
        print(f'[M-Pesa Callback] Amount mismatch for checkout request {result["checkout_request_id"]}')
        return jsonify({'message': 'Callback received'}), 200

    try:
        cursor.execute('BEGIN IMMEDIATE')
        cursor.execute('''
            SELECT * FROM mpesa_stk_requests WHERE checkout_request_id = ?
        ''', (result['checkout_request_id'],))
        payment_request = cursor.fetchone()
        if not payment_request or payment_request['status'] != 'pending':
            conn.rollback()
            conn.close()
            return jsonify({'message': 'Callback received'}), 200

        cursor.execute('''
            SELECT b.*, bu.username AS booker_username
            FROM bookings b
            LEFT JOIN users bu ON b.booker_id = bu.id
            WHERE b.id = ?
        ''', (payment_request['booking_id'],))
        booking = cursor.fetchone()
        if not booking:
            cursor.execute('''
                UPDATE mpesa_stk_requests SET status = 'booking_not_found'
                WHERE checkout_request_id = ?
            ''', (result['checkout_request_id'],))
            conn.commit()
            conn.close()
            return jsonify({'message': 'Callback received'}), 200

        if booking['status'] not in ('pending', 'accepted'):
            cursor.execute('''
                UPDATE mpesa_stk_requests
                SET status = 'duplicate_payment', callback_amount = ?, mpesa_receipt_number = ?
                WHERE checkout_request_id = ?
            ''', (callback_amount, str(receipt_number), result['checkout_request_id']))
            conn.commit()
            conn.close()
            print(f'[M-Pesa Callback] Successful payment received for booking {booking["id"]} in state {booking["status"]}')
            return jsonify({'message': 'Callback received'}), 200

        cursor.execute('''
            UPDATE bookings SET status = 'paid', approval_status = 'waiting_for_event'
            WHERE id = ? AND status IN ('pending', 'accepted')
        ''', (booking['id'],))
        if cursor.rowcount != 1:
            conn.rollback()
            conn.close()
            return jsonify({'message': 'Callback received'}), 200

        cursor.execute('''
            UPDATE mpesa_stk_requests
            SET status = 'paid', callback_amount = ?, mpesa_receipt_number = ?
            WHERE checkout_request_id = ? AND status = 'pending'
        ''', (callback_amount, str(receipt_number), result['checkout_request_id']))
        conn.commit()
        booking_dict = dict(booking)
        booking_dict['status'] = 'paid'
        booking_dict['approval_status'] = 'waiting_for_event'
    except Exception as e:
        conn.rollback()
        conn.close()
        print(f'[M-Pesa Callback] Error updating booking: {e}')
        return jsonify({'message': 'Callback received'}), 200

    conn.close()
    try:
        noti_module.create_notification(
            user_id=booking['booked_id'],
            title='Payment received',
            message=f'{booking["booker_username"] or "The client"} has completed payment for {booking["celebration_title"] or "the event"}. Please perform your service on the event day.',
            notification_type='payment_received',
            related_item_id=booking['id'],
            priority='high',
            action_url=f'/bookings?tab=received&id={booking["id"]}',
            action_label='View Details'
        )
    except Exception:
        pass
    send_payment_approved_notification(booking_dict)
    print(f'[M-Pesa Callback] Booking {booking["id"]} marked paid (KES {callback_amount})')
    return jsonify({'message': 'Callback received'}), 200


@book_bp.route('/api/mpesa/callback/b2c/result', methods=['POST'])
def mpesa_b2c_result_callback():
    """Apply a B2C result only to its matching, still-processing payout."""
    data = request.get_json(silent=True)
    result = mpesa_module.handle_b2c_result_callback(data)
    if not result.get('valid'):
        return jsonify({'message': result.get('message', 'Invalid B2C callback')}), 400

    conn = get_book_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        payout = conn.execute('''
            SELECT p.*, b.id AS booking_record_id, b.booked_id, b.booked_role,
                   b.payout_status AS booking_payout_status, b.celebration_title,
                   b.daily_rate, b.billable_days
            FROM mpesa_b2c_payouts p
            JOIN bookings b ON b.id = p.booking_id
            WHERE p.conversation_id = ? AND p.originator_conversation_id = ?
        ''', (result['conversation_id'], result['originator_conversation_id'])).fetchone()

        eligible_payout_states = ('processing', 'timeout')
        eligible_booking_states = ('processing', 'payout_review')
        if (
            not payout
            or payout['status'] not in eligible_payout_states
            or payout['booking_payout_status'] not in eligible_booking_states
        ):
            conn.rollback()
            return jsonify({'ResultCode': 0, 'ResultDesc': 'Callback received'}), 200

        result_description = result['result_desc'][:500]
        if not result['success']:
            conn.execute('''
                UPDATE mpesa_b2c_payouts
                SET status = 'failed', result_code = ?, result_description = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE payout_id = ? AND status IN ('processing', 'timeout')
            ''', (result['result_code'], result_description, payout['payout_id']))
            conn.execute('''
                UPDATE bookings SET payout_status = 'payout_failed'
                WHERE id = ? AND payout_status IN ('processing', 'payout_review')
            ''', (payout['booking_id'],))
            conn.commit()
            return jsonify({'ResultCode': 0, 'ResultDesc': 'Callback received'}), 200

        try:
            callback_decimal = Decimal(str(result['amount']))
            if not callback_decimal.is_finite() or callback_decimal != callback_decimal.to_integral_value():
                raise InvalidOperation
            callback_amount = int(callback_decimal)
        except (InvalidOperation, TypeError, ValueError):
            callback_amount = None

        receipt_number = result['receipt_number']
        if callback_amount != payout['expected_amount'] or not receipt_number:
            conn.execute('''
                UPDATE mpesa_b2c_payouts
                SET status = 'amount_mismatch', result_code = ?, result_description = ?,
                    callback_amount = ?, transaction_id = ?, updated_at = CURRENT_TIMESTAMP
                WHERE payout_id = ? AND status IN ('processing', 'timeout')
            ''', (
                result['result_code'], result_description, callback_amount,
                result['transaction_id'] or None, payout['payout_id'],
            ))
            conn.execute('''
                UPDATE bookings SET payout_status = 'payout_review'
                WHERE id = ? AND payout_status IN ('processing', 'payout_review')
            ''', (payout['booking_id'],))
            conn.commit()
            return jsonify({'ResultCode': 0, 'ResultDesc': 'Callback received'}), 200

        payout_update = conn.execute('''
            UPDATE mpesa_b2c_payouts
            SET status = 'paid', result_code = ?, result_description = ?, callback_amount = ?,
                transaction_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE payout_id = ? AND status IN ('processing', 'timeout')
        ''', (
            result['result_code'], result_description, callback_amount,
            result['transaction_id'] or receipt_number, payout['payout_id'],
        ))
        booking_update = conn.execute('''
            UPDATE bookings SET payout_status = 'paid', payout_at = ?
            WHERE id = ? AND payout_status IN ('processing', 'payout_review')
        ''', (datetime.now().isoformat(), payout['booking_id']))
        if payout_update.rowcount != 1 or booking_update.rowcount != 1:
            conn.rollback()
            return jsonify({'ResultCode': 0, 'ResultDesc': 'Callback received'}), 200
        conn.commit()
        booking = dict(payout)
        booking['id'] = payout['booking_record_id']
        booking['payout_status'] = 'paid'
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    try:
        noti_module.create_notification(
            user_id=booking['booked_id'],
            title='Payout confirmed',
            message=f'Your provider payout of KES {callback_amount:.0f} has been confirmed by M-Pesa.',
            notification_type='payout',
            related_item_id=booking['id'],
            priority='high',
            action_url=f'/bookings?tab=received&id={booking["id"]}',
            action_label='View Details'
        )
    except Exception:
        pass
    try:
        apply_popularity_bonus(booking['booked_id'], booking['booked_role'])
    except Exception:
        pass
    send_payout_notification(booking)
    return jsonify({'ResultCode': 0, 'ResultDesc': 'Callback received'}), 200


@book_bp.route('/api/mpesa/callback/b2c/timeout', methods=['POST'])
def mpesa_b2c_timeout_callback():
    """Mark a correlated payout timeout for manual review to avoid duplicate transfers."""
    data = request.get_json(silent=True)
    result = mpesa_module.handle_b2c_timeout_callback(data)
    if not result.get('valid'):
        return jsonify({'message': result.get('message', 'Invalid timeout callback')}), 400

    conn = get_book_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        payout = conn.execute('''
            SELECT payout_id, booking_id FROM mpesa_b2c_payouts
            WHERE conversation_id = ? AND originator_conversation_id = ? AND status = 'processing'
        ''', (result['conversation_id'], result['originator_conversation_id'])).fetchone()
        if payout:
            conn.execute('''
                UPDATE mpesa_b2c_payouts
                SET status = 'timeout', result_description = 'Safaricom payout callback timed out',
                    updated_at = CURRENT_TIMESTAMP
                WHERE payout_id = ? AND status = 'processing'
            ''', (payout['payout_id'],))
            conn.execute('''
                UPDATE bookings SET payout_status = 'payout_review'
                WHERE id = ? AND payout_status = 'processing'
            ''', (payout['booking_id'],))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return jsonify({'ResultCode': 0, 'ResultDesc': 'Timeout callback received'}), 200
