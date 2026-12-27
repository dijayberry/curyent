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
        self.assertIn(b'KES 18300', response.data)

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

    def test_single_booking_uses_saved_rate_and_charges_elapsed_24_hour_periods(self):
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
        self.assertEqual(response.get_json()['original_total'], 54900)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['daily_rate'], 15000)
        self.assertEqual(booking['billable_days'], 3)
        self.assertEqual(booking['charging_fee'], 9900)
        self.assertEqual(booking['total_amount'], 54900)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 45000)

    def test_booking_charge_adds_22_percent_to_rounded_payout_then_applies_discount(self):
        conn = main_db.get_db()
        conn.execute(
            'UPDATE users SET role = ? WHERE id = ?',
            ('dj', self.client_user_id),
        )
        conn.execute(
            'UPDATE photographer_profiles SET daily_rate = ? WHERE user_id = ?',
            (1000.49, self.provider_id),
        )
        conn.commit()
        conn.close()

        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id
        listing_response = self.client.get('/bookings')
        self.assertIn(b'KES 1220', listing_response.data)

        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'event_start_date': '2026-03-10',
            'celebration_type': 'Wedding',
            'celebration_title': 'Rounded payout wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(book_module.get_booking_payout_amount(booking), 1000)
        self.assertEqual(booking['charging_fee'], 220)
        self.assertEqual(booking['discount_amount'], 61)
        self.assertEqual(booking['total_amount'], 1159)

        booker_page = self.client.get('/bookings')
        self.assertIn(b'Booking amount: KES 1220', booker_page.data)
        self.assertIn(b'\xf0\x9f\x8e\x89 Discount off (5.0%): KES 61', booker_page.data)
        self.assertIn(b'Total amount: KES 1159', booker_page.data)

        with self.client.session_transaction() as session:
            session['user_id'] = self.provider_id
        provider_page = self.client.get('/bookings')
        self.assertIn(b'Booking amount: KES 1220', provider_page.data)
        self.assertIn(b'\xf0\x9f\x8e\x89 Discount off (5.0%): KES 61', provider_page.data)
        self.assertIn(b'Total amount: KES 1159', provider_page.data)

    def test_booking_page_shows_all_price_labels_when_no_discount_applies(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'event_start_date': '2026-03-10',
            'celebration_type': 'Wedding',
            'celebration_title': 'No discount wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        booking_page = self.client.get('/bookings')
        self.assertIn(b'Booking amount: KES 18300', booking_page.data)
        self.assertIn(b'Discount off (0.0%): KES 0', booking_page.data)
        self.assertIn(b'Total amount: KES 18300', booking_page.data)

    def test_billable_days_count_started_24_hour_periods(self):
        cases = [
            ('2026-03-10', '2026-03-11', '10:00', '09:00', 1),
            ('2026-03-10', '2026-03-11', '10:00', '10:00', 1),
            ('2026-03-10', '2026-03-11', '10:00', '11:00', 2),
            ('2026-03-10', '2026-03-12', '10:00', '10:00', 2),
            ('2026-03-10', '2026-03-12', '10:00', '10:01', 3),
        ]
        for start_date, end_date, start_time, end_time, expected_days in cases:
            with self.subTest(start=start_date, end=end_date, end_time=end_time):
                self.assertEqual(
                    book_module.get_billable_days(
                        'photographer', start_date, end_date, start_time, end_time
                    ),
                    expected_days,
                )

    def test_under_24_hour_overnight_booking_charges_and_pays_one_daily_amount(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'daily_rate': 1,
            'event_start_date': '2026-03-10',
            'event_end_date': '2026-03-11',
            'celebration_type': 'Wedding',
            'celebration_title': 'Overnight wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '09:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['original_total'], 18300)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['billable_days'], 1)
        self.assertEqual(booking['total_amount'], 18300)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 15000)

    def test_booking_over_24_hours_charges_and_pays_for_two_daily_periods(self):
        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        response = self.client.post('/api/book', json={
            'booked_id': self.provider_id,
            'booked_role': 'photographer',
            'daily_rate': 1,
            'event_start_date': '2026-03-10',
            'event_end_date': '2026-03-11',
            'celebration_type': 'Wedding',
            'celebration_title': 'Long wedding',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '11:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['original_total'], 36600)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['billable_days'], 2)
        self.assertEqual(booking['charging_fee'], 6600)
        self.assertEqual(booking['total_amount'], 36600)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 30000)

    def test_provider_earnings_use_each_booking_billable_day_snapshot(self):
        conn = book_module.get_book_db()
        conn.execute('''
            INSERT INTO bookings (
                booker_id, booked_id, booked_role, daily_rate, billable_days,
                charging_fee, total_amount, status
            ) VALUES (?, ?, 'photographer', 15000, 3, 9900, 54900, 'accepted')
        ''', (self.client_user_id, self.provider_id))
        conn.commit()
        conn.close()

        stats = profile_module.get_ranking_stats(self.provider_id)

        self.assertEqual(stats['total_earnings'], 45000)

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
        self.assertEqual(response.get_json()['original_total'], 36601)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['daily_rate'], 15000.25)
        self.assertEqual(booking['billable_days'], 2)
        self.assertEqual(booking['charging_fee'], 6600)
        self.assertEqual(booking['total_amount'], 36601)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 30001)

    def test_multi_booking_uses_saved_rates_and_elapsed_24_hour_periods(self):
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
        self.assertEqual(response.get_json()['total_original'], 73200)
        self.assertEqual(response.get_json()['total_final'], 65880)
        conn = book_module.get_book_db()
        bookings = conn.execute('SELECT * FROM bookings ORDER BY id').fetchall()
        conn.close()
        self.assertEqual([booking['daily_rate'] for booking in bookings], [15000, 5000])
        self.assertEqual([booking['billable_days'] for booking in bookings], [3, 3])
        self.assertEqual([booking['charging_fee'] for booking in bookings], [9900, 3300])
        self.assertEqual([book_module.get_booking_payout_amount(booking) for booking in bookings], [45000, 15000])

    def test_tent_booking_uses_all_inventory_as_event_payout_plus_22_percent(self):
        main_conn = main_db.get_db()
        cursor = main_conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
            ('sample-tent-provider', 'tents@example.com', 'password-hash', 'tent'),
        )
        tent_provider_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO tent_inventory (user_id, daily_rate, total_tents) VALUES (?, ?, ?)',
            (tent_provider_id, 2500, 8),
        )
        main_conn.commit()
        main_conn.close()

        with self.client.session_transaction() as session:
            session['user_id'] = self.client_user_id

        listing_response = self.client.get('/bookings')
        self.assertIn(b'Tent package total (all available tents)', listing_response.data)
        self.assertIn(b'KES 24400', listing_response.data)

        response = self.client.post('/api/book', json={
            'booked_id': tent_provider_id,
            'booked_role': 'tent',
            'daily_rate': 1,
            'event_start_date': '2026-03-10',
            'event_end_date': '2026-03-12',
            'celebration_type': 'Wedding',
            'celebration_title': 'Tent booking',
            'venue_location': 'Nairobi',
            'start_time': '10:00',
            'end_time': '18:00',
            'attendees_count': 100,
        })

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()['original_total'], 24400)
        conn = book_module.get_book_db()
        booking = conn.execute('SELECT * FROM bookings').fetchone()
        conn.close()
        self.assertEqual(booking['daily_rate'], 20000)
        self.assertEqual(booking['billable_days'], 1)
        self.assertEqual(booking['charging_fee'], 4400)
        self.assertEqual(book_module.get_booking_payout_amount(booking), 20000)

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