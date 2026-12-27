import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

import templates.account.db as main_db
import templates.book.book as book_module
import templates.profile.profile as profile_module


class BookingPageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.db_patches = [
            patch.object(main_db, 'DB_PATH', os.path.join(self.temp_dir.name, 'curyent.db')),
            patch.object(book_module, 'BOOK_DB_PATH', os.path.join(self.temp_dir.name, 'booking.db')),
            patch.object(profile_module, 'PROBASE_DB_PATH', os.path.join(self.temp_dir.name, 'probase.db')),
        ]
        for db_patch in self.db_patches:
            db_patch.start()
            self.addCleanup(db_patch.stop)

        main_db.init_db()
        main_conn = main_db.get_db()
        cursor = main_conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
            ('client-user', 'client@example.com', 'password-hash', 'client'),
        )
        self.client_user_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
            ('sample-photographer', 'provider@example.com', 'password-hash', 'photographer'),
        )
        self.provider_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO photographer_profiles (user_id, daily_rate) VALUES (?, ?)',
            (self.provider_id, 15000),
        )
        main_conn.commit()
        main_conn.close()

        book_module.ensure_book_db_initialized()
        profile_module.ensure_probase_initialized()

        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        app = Flask(__name__, template_folder=os.path.join(project_root, 'templates'))
        app.secret_key = 'test-secret'
        app.register_blueprint(book_module.book_bp)
        self.client = app.test_client()

    def test_signed_in_user_can_open_bookings_and_see_canonical_provider_profile(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.get('/bookings')

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'sample-photographer', response.data)
        self.assertIn(b'KES 27000', response.data)

    def test_provider_deep_link_loads_rate_from_canonical_profile_table(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.get(f'/bookings?provider_id={self.provider_id}')

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'openBookingModal(', response.data)
        self.assertIn(b'sample-photographer', response.data)

    def test_provider_cannot_preselect_their_own_profile(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.provider_id

        response = self.client.get(f'/bookings?provider_id={self.provider_id}')

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'openBookingModal(', response.data)
        self.assertNotIn(b'sample-photographer', response.data)

    def test_provider_cannot_create_a_booking_with_themselves(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.provider_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'event_start_date': '2026-03-10',
            'celebration_type': 'Wedding',
            'celebration_title': 'Self booking attempt',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 400)
        self.assertIn('cannot book yourself', response.get_json()['message'].lower())
        conn = book_module.get_book_db()
        booking_count = conn.execute('SELECT COUNT(*) FROM bookings').fetchone()[0]
        conn.close()
        self.assertEqual(booking_count, 0)

    def test_single_booking_uses_saved_rate_and_charges_each_event_day(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'daily_rate': 1,
            'event_start_date': '2026-03-10',
            'event_end_date': '2026-03-12',
            'celebration_type': 'Wedding',
            'celebration_title': 'Three-day wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['original_total'], 81000)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['daily_rate'], 15000)
        self.assertEqual(booking['billable_days'], 3)
        self.assertEqual(booking['charging_fee'], 36000)
        self.assertEqual(booking['total_amount'], 81000)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 45000)

    def test_fractional_rates_round_charges_and_payouts_to_whole_kes(self):
        conn = main_db.get_db()
        conn.execute(
            'UPDATE photographer_profiles SET daily_rate = ? WHERE user_id = ?',
            (15000.25, self.provider_id),
        )
        conn.commit()
        conn.close()

        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'daily_rate': 1,
            'event_start_date': '2026-03-10',
            'event_end_date': '2026-03-11',
            'celebration_type': 'Wedding',
            'celebration_title': 'Fractional-rate wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['original_total'], 54001)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['daily_rate'], 15000.25)
        self.assertEqual(booking['billable_days'], 2)
        self.assertEqual(booking['charging_fee'], 24000)
        self.assertEqual(booking['total_amount'], 54001)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 30001)

    def test_multi_booking_uses_saved_rates_and_each_event_day(self):
        main_conn = main_db.get_db()
        cursor = main_conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
            ('sample-venue', 'venue@example.com', 'password-hash', 'venue'),
        )
        venue_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO event_venues (user_id, daily_rate) VALUES (?, ?)',
            (venue_id, 5000),
        )
        main_conn.commit()
        main_conn.close()

        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book/multi', json={
            'providers': [
                {'booked_id': self.provider_id, 'booked_role': 'photographer', 'daily_rate': 1},
                {'booked_id': venue_id, 'booked_role': 'venue', 'daily_rate': 1},
            ],
            'event_start_date': '2026-03-10',
            'event_end_date': '2026-03-12',
            'celebration_type': 'Wedding',
            'celebration_title': 'Three-day wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['total_original'], 108000)
        self.assertEqual(response.get_json()['total_final'], 97200)
        conn = book_module.get_book_db()
        bookings = conn.execute('SELECT * FROM bookings ORDER BY id').fetchall()
        conn.close()
        self.assertEqual([booking['daily_rate'] for booking in bookings], [15000, 5000])
        self.assertEqual([booking['billable_days'] for booking in bookings], [3, 3])
        self.assertEqual([booking['charging_fee'] for booking in bookings], [36000, 12000])
        self.assertEqual([book_module.get_booking_payout_amount(booking) for booking in bookings], [45000, 15000])

    def test_legacy_bookings_migrate_with_one_billable_day(self):
        legacy_path = os.path.join(self.temp_dir.name, 'legacy-booking.db')
        conn = sqlite3.connect(legacy_path)
        conn.execute('''
            CREATE TABLE bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booker_id INTEGER NOT NULL,
                booked_id INTEGER NOT NULL,
                booked_role TEXT NOT NULL,
                daily_rate REAL NOT NULL,
                charging_fee REAL NOT NULL,
                total_amount REAL NOT NULL
            )
        ''')
        conn.execute(
            'INSERT INTO bookings (booker_id, booked_id, booked_role, daily_rate, charging_fee, total_amount) VALUES (1, 2, ?, 1000, 800, 1800)',
            ('photographer',),
        )
        conn.commit()
        conn.close()

        with patch.object(book_module, 'BOOK_DB_PATH', legacy_path):
            book_module.init_book_db()
            conn = book_module.get_book_db()
            booking = conn.execute('SELECT billable_days FROM bookings WHERE id = 1').fetchone()
            conn.close()

        self.assertEqual(booking['billable_days'], 1)

    def test_booking_rejects_end_date_before_start_date(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'daily_rate': 15000,
            'event_start_date': '2026-03-12',
            'event_end_date': '2026-03-10',
            'celebration_type': 'Wedding',
            'celebration_title': 'Invalid date range',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 400)
        self.assertIn('end date', response.get_json()['message'].lower())
        conn = book_module.get_book_db()
        booking_count = conn.execute('SELECT COUNT(*) FROM bookings').fetchone()[0]
        conn.close()
        self.assertEqual(booking_count, 0)


if __name__ == '__main__':
    unittest.main()