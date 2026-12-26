import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from flask import Flask

import templates.account.db as main_db
import templates.admin.admin as admin_module
import templates.social.social as social_module


class SocialDatabaseResetTests(unittest.TestCase):
    def test_reset_clears_social_records_and_keeps_tables(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            main_path = Path(temp_dir) / 'curyent.db'
            social_path = Path(temp_dir) / 'social.db'
            conn = sqlite3.connect(main_path)
            conn.execute('''
                CREATE TABLE users (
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
            conn.executemany(
                'INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
                [
                    ('client', 'client@example.com', 'hashed', 'client'),
                    ('provider', 'provider@example.com', 'hashed', 'provider'),
                ],
            )
            conn.commit()
            conn.close()

            with patch.object(main_db, 'DB_PATH', str(main_path)), patch.object(
                social_module, 'SOCIAL_DB_PATH', str(social_path)
            ):
                social_module.init_social_db()
                conn = social_module.get_social_db()
                conn.execute(
                    "INSERT INTO friends (user_id, friend_id, status) VALUES (1, 2, 'following')"
                )
                conn.commit()
                conn.close()

                social_module.reset_social_db()

                conn = social_module.get_social_db()
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM users').fetchone()[0], 0)
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM friends').fetchone()[0], 0)
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
                conn.close()

            self.assertTrue({'users', 'friends'}.issubset(tables))


class AdminResetEndpointTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        self.app.register_blueprint(admin_module.admin_bp)
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['admin_authenticated'] = True

    def test_endpoint_reports_partial_reset_failure(self):
        fake_curyent = ModuleType('curyent')
        fake_curyent.reset_all_databases = lambda: (['curyent.db'], ['social.db: locked'])

        with patch.dict(sys.modules, {'curyent': fake_curyent}):
            response = self.client.post('/admin/api/reset-databases')

        self.assertEqual(response.status_code, 500)
        self.assertFalse(response.json['success'])
        self.assertEqual(response.json['reset_failed'], ['social.db: locked'])
        self.assertIn('admin.db (admin access and UI settings)', response.json['reset_preserved'])

    def test_endpoint_reports_successful_reset(self):
        fake_curyent = ModuleType('curyent')
        fake_curyent.reset_all_databases = lambda: (
            ['curyent.db', 'social.db'],
            [],
        )

        with patch.dict(sys.modules, {'curyent': fake_curyent}):
            response = self.client.post('/admin/api/reset-databases')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['success'])
        self.assertEqual(response.json['reset_failed'], [])


if __name__ == '__main__':
    unittest.main()