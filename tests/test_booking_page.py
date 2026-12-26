import os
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


if __name__ == '__main__':
    unittest.main()