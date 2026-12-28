import importlib
import os
import tempfile
import unittest
from unittest.mock import patch

import templates.account.db as account_db
import templates.admin.admin_db as admin_db
import templates.book.book as book_module
import templates.chat.chat as chat_module
import templates.notifications.noti as notifications_module
import templates.profile.profile as profile_module
import templates.social.social as social_module


class ProviderDiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        db_directory = cls.temp_dir.name
        cls.db_patches = [
            patch.object(account_db, 'DB_PATH', os.path.join(db_directory, 'curyent.db')),
            patch.object(book_module, 'BOOK_DB_PATH', os.path.join(db_directory, 'booking.db')),
            patch.object(profile_module, 'PROBASE_DB_PATH', os.path.join(db_directory, 'probase.db')),
            patch.object(chat_module, 'CHAT_DB_PATH', os.path.join(db_directory, 'chatbase.db')),
            patch.object(notifications_module, 'NOTI_DB_PATH', os.path.join(db_directory, 'notibase.db')),
            patch.object(admin_db, 'ADMIN_DB_PATH', os.path.join(db_directory, 'admin.db')),
            patch.object(social_module, 'SOCIAL_DB_PATH', os.path.join(db_directory, 'social.db')),
        ]
        for db_patch in cls.db_patches:
            db_patch.start()

        cls.secret_patch = patch.dict(os.environ, {'SECRET_KEY': 'provider-test-secret'})
        cls.secret_patch.start()
        cls.app_module = importlib.import_module('curyent')
        cls.client = cls.app_module.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.secret_patch.stop()
        for db_patch in reversed(cls.db_patches):
            db_patch.stop()
        cls.temp_dir.cleanup()

    def setUp(self):
        conn = account_db.get_db()
        conn.execute('DELETE FROM users')
        conn.commit()
        self.provider_ids = {}
        providers = [
            ('venue', 'event_venues', 'daily_rate', 15000),
            ('photographer', 'photographer_profiles', 'daily_rate', 12000),
            ('tent', 'tent_inventory', 'daily_rate', 9000),
            ('caterer', 'caterer_profiles', 'daily_rate', 18000),
        ]
        for role, table, rate_column, rate in providers:
            cursor = conn.execute(
                'INSERT INTO users (username, email, password, role, location) VALUES (?, ?, ?, ?, ?)',
                (f'{role}-user', f'{role}@example.com', 'password-hash', role, 'Nairobi'),
            )
            user_id = cursor.lastrowid
            if role == 'tent':
                conn.execute(
                    f'INSERT INTO {table} (user_id, {rate_column}, total_tents) VALUES (?, ?, ?)',
                    (user_id, rate, 2),
                )
            else:
                conn.execute(
                    f'INSERT INTO {table} (user_id, {rate_column}) VALUES (?, ?)', (user_id, rate)
                )
            self.provider_ids[role] = user_id
        conn.commit()
        conn.close()

    def test_homepage_provider_sections_use_rates_from_signup_profiles(self):
        expected_rates = {
            'venue': 15000,
            'photographer': 12000,
            'tent': 18000,
            'caterer': 18000,
        }
        for role, expected_rate in expected_rates.items():
            with self.subTest(role=role):
                response = self.client.get(f'/api/users-by-role?role={role}')
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json['success'])
                user = next(
                    item for item in response.json['users']
                    if item['id'] == self.provider_ids[role]
                )
                self.assertEqual(user['price'], expected_rate)

    def test_signed_in_provider_does_not_see_their_own_homepage_card(self):
        conn = account_db.get_db()
        cursor = conn.execute(
            'INSERT INTO users (username, email, password, role, location) VALUES (?, ?, ?, ?, ?)',
            ('another-photographer', 'another@example.com', 'password-hash', 'photographer', 'Nairobi'),
        )
        other_provider_id = cursor.lastrowid
        conn.execute(
            'INSERT INTO photographer_profiles (user_id, daily_rate) VALUES (?, ?)',
            (other_provider_id, 16000),
        )
        conn.commit()
        conn.close()

        with self.client.session_transaction() as session:
            session['user_id'] = self.provider_ids['photographer']

        response = self.client.get('/api/users-by-role?role=photographer')

        self.assertEqual(response.status_code, 200)
        provider_ids = {user['id'] for user in response.json['users']}
        self.assertNotIn(self.provider_ids['photographer'], provider_ids)
        self.assertIn(other_provider_id, provider_ids)

    def test_suspended_provider_is_hidden_and_cannot_be_booked(self):
        provider_id = self.provider_ids['venue']
        conn = account_db.get_db()
        conn.execute('UPDATE users SET is_active = 0 WHERE id = ?', (provider_id,))
        conn.commit()
        conn.close()

        response = self.client.get('/api/users-by-role?role=venue')

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(provider_id, {user['id'] for user in response.json['users']})
        self.assertIsNone(book_module.get_provider_rate(provider_id, 'venue'))


if __name__ == '__main__':
    unittest.main()