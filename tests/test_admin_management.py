import sqlite3
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from flask import Flask, session as flask_session
from werkzeug.security import generate_password_hash

import templates.account.db as account_db
import templates.account.acc as account_module
import templates.admin.admin as admin_module
import templates.chat.chat as chat_module
import templates.notifications.noti as noti_module
import templates.profile.profile as profile_module
import templates.social.social as social_module
from templates.admin.admin import admin_bp


class AdminManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        paths = {
            account_db: 'DB_PATH',
            profile_module: 'PROBASE_DB_PATH',
            social_module: 'SOCIAL_DB_PATH',
            chat_module: 'CHAT_DB_PATH',
            noti_module: 'NOTI_DB_PATH',
            admin_module.book_module: 'BOOK_DB_PATH',
            admin_module.admin_db: 'ADMIN_DB_PATH',
        }
        for module, attribute in paths.items():
            patcher = patch.object(module, attribute, str(Path(self.temp_dir.name) / f'{attribute}.db'))
            patcher.start()
            self.addCleanup(patcher.stop)

        account_db.init_db()
        self.user_id = self._create_user('provider-one', 'venue')
        self.second_user_id = self._create_user('client-one', 'client')
        profile_module.init_probase_db()
        profile_module.sync_users_to_probase_db()
        social_module.init_social_db()
        chat_module.init_db()
        noti_module.init_db()
        for module, attribute in paths.items():
            sqlite3.connect(getattr(module, attribute)).close()

        app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        app.secret_key = 'test-secret'
        app.config['TESTING'] = True
        app.register_blueprint(account_module.account_bp)
        app.register_blueprint(admin_bp)

        @app.route('/test-session-state')
        def test_session_state():
            return 'active' if flask_session.get('user_id') else 'anonymous'
        self.app = app
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['admin_authenticated'] = True

    def _create_user(self, username, role):
        conn = account_db.get_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO users (username, email, password, role, title, phone, location)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (username, f'{username}@example.com', generate_password_hash('temporary-test-password'),
              role, role.title(), '0700000000', 'Nairobi'))
        user_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return user_id

    def _create_venue_profile(self):
        conn = account_db.get_db()
        conn.execute('''
            INSERT INTO event_venues (user_id, venue_name, venue_type, capacity, daily_rate, national_id)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (self.user_id, 'Sample Hall', 'indoor', 120, 10000, 'private-id-value'))
        conn.commit()
        conn.close()

    def test_management_pages_render_and_require_admin_login(self):
        with self.client.session_transaction() as session:
            session.clear()
        for path in ('/admin/providers', '/admin/community', '/admin/communications', '/admin/backup/databases', '/admin/system'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)

        with self.client.session_transaction() as session:
            session['admin_authenticated'] = True
        self._create_venue_profile()
        for path, expected in (
            ('/admin/providers', b'Provider Profiles'),
            ('/admin/community', b'Community Management'),
            ('/admin/communications', b'Messages & Alerts'),
            ('/admin/system', b'Download Database Backup'),
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(expected, response.data)

    def test_system_page_shows_database_and_application_health(self):
        response = self.client.get('/admin/system')
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('System Health', html)
        self.assertIn('curyent.db', html)
        self.assertIn('Healthy', html)
        self.assertIn('Application folders', html)
        self.assertNotIn(str(self.temp_dir.name), html)

    def test_system_page_flags_corrupt_database_without_showing_error_details(self):
        Path(account_db.DB_PATH).write_bytes(b'not a valid SQLite database')

        response = self.client.get('/admin/system')
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('curyent.db', html)
        self.assertIn('Check required', html)
        self.assertNotIn('not a database', html)

    def test_provider_profile_edit_uses_allowlist_and_never_returns_national_id(self):
        self._create_venue_profile()
        response = self.client.get(f'/admin/api/providers/{self.user_id}')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'private-id-value', response.data)
        field_names = {field['key'] for field in response.get_json()['fields']}
        self.assertIn('daily_rate', field_names)
        self.assertNotIn('national_id', field_names)

        updated = self.client.put(
            f'/admin/api/providers/{self.user_id}',
            json={'profile': {'daily_rate': '12500'}},
        )
        self.assertEqual(updated.status_code, 200)
        conn = account_db.get_db()
        saved_rate = conn.execute('SELECT daily_rate FROM event_venues WHERE user_id = ?', (self.user_id,)).fetchone()[0]
        conn.close()
        self.assertEqual(saved_rate, 12500)

        forbidden = self.client.put(
            f'/admin/api/providers/{self.user_id}',
            json={'profile': {'national_id': 'overwrite'}},
        )
        self.assertEqual(forbidden.status_code, 400)
        self.assertIn(b'cannot be edited', forbidden.data)

    def test_provider_prices_and_counts_reject_invalid_values(self):
        self._create_venue_profile()
        for value in ('0', '-1', 'NaN', 'Infinity'):
            with self.subTest(value=value):
                response = self.client.put(
                    f'/admin/api/providers/{self.user_id}',
                    json={'profile': {'daily_rate': value}},
                )
                self.assertEqual(response.status_code, 400)

    def test_community_page_and_moderation_actions(self):
        self._create_venue_profile()
        conn = profile_module.get_probase_db()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO posts (user_id, image_path, caption) VALUES (?, ?, ?)',
                       (self.user_id, '/static/uploads/sample.png', 'Sample post'))
        post_id = cursor.lastrowid
        cursor.execute('INSERT INTO feedback (user_id, from_user_id, rating, comment) VALUES (?, ?, ?, ?)',
                       (self.user_id, self.second_user_id, 5, 'Helpful review'))
        review_id = cursor.lastrowid
        conn.commit()
        conn.close()

        conn = social_module.get_social_db()
        cursor = conn.cursor()
        cursor.execute("INSERT INTO friends (user_id, friend_id, status) VALUES (?, ?, 'following')",
                       (self.second_user_id, self.user_id))
        follow_id = cursor.lastrowid
        conn.commit()
        conn.close()

        response = self.client.get('/admin/community?search=Helpful')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Helpful review', response.data)
        self.assertNotIn(b'Sample post', response.data)

        for item_type, item_id, getter in (
            ('posts', post_id, profile_module.get_probase_db),
            ('reviews', review_id, profile_module.get_probase_db),
            ('follows', follow_id, social_module.get_social_db),
        ):
            with self.subTest(item_type=item_type):
                deleted = self.client.delete(f'/admin/api/community/{item_type}/{item_id}')
                self.assertEqual(deleted.status_code, 200)
                conn = getter()
                table = {'posts': 'posts', 'reviews': 'feedback', 'follows': 'friends'}[item_type]
                remaining = conn.execute(f'SELECT COUNT(*) FROM {table} WHERE id = ?', (item_id,)).fetchone()[0]
                conn.close()
                self.assertEqual(remaining, 0)

    def test_communications_review_message_moderation_and_notification_updates(self):
        conn = chat_module.get_db()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO conversations (user1_id, user2_id) VALUES (?, ?)',
                       (self.user_id, self.second_user_id))
        conversation_id = cursor.lastrowid
        cursor.execute('INSERT INTO messages (conversation_id, sender_id, text) VALUES (?, ?, ?)',
                       (conversation_id, self.second_user_id, 'A private support message'))
        message_id = cursor.lastrowid
        conn.commit()
        conn.close()

        conn = noti_module.get_db()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO notifications (user_id, title, message) VALUES (?, ?, ?)',
                       (self.user_id, 'Booking update', 'Please review your event'))
        notification_id = cursor.lastrowid
        conn.commit()
        conn.close()

        page = self.client.get('/admin/communications')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'A private support message', page.data)
        messages = self.client.get(f'/admin/api/conversations/{conversation_id}')
        self.assertEqual(messages.status_code, 200)
        self.assertEqual(messages.get_json()['messages'][0]['text'], 'A private support message')

        updated = self.client.put(f'/admin/api/notifications/{notification_id}', json={'is_read': True})
        self.assertEqual(updated.status_code, 200)
        conn = noti_module.get_db()
        state = conn.execute('SELECT is_read FROM notifications WHERE id = ?', (notification_id,)).fetchone()[0]
        conn.close()
        self.assertEqual(state, 1)

        deleted = self.client.delete(f'/admin/api/messages/{message_id}')
        self.assertEqual(deleted.status_code, 200)

    def test_user_api_and_table_browser_do_not_expose_password_or_identity_values(self):
        self._create_venue_profile()
        user_response = self.client.get(f'/admin/api/users/{self.user_id}')
        self.assertEqual(user_response.status_code, 200)
        self.assertNotIn('password', user_response.get_json())
        self.assertNotIn('private-id-value', user_response.get_data(as_text=True))

        table_response = self.client.get('/admin/api/table/curyent.db/users')
        self.assertEqual(table_response.status_code, 200)
        self.assertNotIn('password', table_response.get_json()['columns'])
        self.assertNotIn('temporary-test-password', table_response.get_data(as_text=True))

        profile_table_response = self.client.get('/admin/api/table/curyent.db/event_venues')
        self.assertEqual(profile_table_response.status_code, 200)
        self.assertNotIn('national_id', profile_table_response.get_json()['columns'])
        self.assertNotIn('private-id-value', profile_table_response.get_data(as_text=True))

    def test_database_backup_is_admin_only_and_contains_consistent_snapshots(self):
        response = self.client.get('/admin/backup/databases')
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers['Cache-Control'])
        with ZipFile(BytesIO(response.data)) as archive:
            expected_files = {
                'databases/curyent.db', 'databases/booking.db', 'databases/probase.db',
                'databases/chatbase.db', 'databases/notibase.db', 'databases/admin.db',
                'databases/social.db',
            }
            self.assertEqual(set(archive.namelist()), expected_files)
            for name in expected_files:
                snapshot = sqlite3.connect(':memory:')
                snapshot.deserialize(archive.read(name))
                self.assertEqual(snapshot.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                snapshot.close()

    def test_suspending_account_blocks_password_passkey_and_existing_session(self):
        self.assertIsNotNone(account_db.login_user('provider-one', 'temporary-test-password'))
        credential_id = b'suspended-provider-credential'
        conn = account_db.get_db()
        conn.execute('''
            INSERT INTO webauthn_credentials
                (user_id, credential_id, credential_public_key, user_handle, sign_count, transports)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (self.user_id, credential_id, b'test-public-key', b'test-user-handle', 0, '[]'))
        conn.commit()
        conn.close()
        self.assertIsNotNone(account_db.get_webauthn_credential(credential_id))
        with self.client.session_transaction() as user_session:
            user_session['user_id'] = self.user_id
            user_session['username'] = 'provider-one'
            self.assertEqual(user_session['user_id'], self.user_id)
        self.assertTrue(account_db.user_is_active(self.user_id))

        active_session = self.client.get('/test-session-state')
        self.assertEqual(active_session.get_data(as_text=True), 'active')

        response = self.client.put(f'/admin/api/users/{self.user_id}', json={'is_active': 0})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(account_db.login_user('provider-one', 'temporary-test-password'))
        self.assertIsNone(account_db.get_webauthn_credential(credential_id))

        suspended_session = self.client.get('/test-session-state')
        self.assertEqual(suspended_session.get_data(as_text=True), 'anonymous')
        with self.client.session_transaction() as user_session:
            self.assertNotIn('user_id', user_session)
            self.assertNotIn('admin_authenticated', user_session)

        with self.client.session_transaction() as admin_session:
            admin_session['admin_authenticated'] = True
        reactivated = self.client.put(f'/admin/api/users/{self.user_id}', json={'is_active': 1})
        self.assertEqual(reactivated.status_code, 200)
        self.assertIsNotNone(account_db.login_user('provider-one', 'temporary-test-password'))
        self.assertIsNotNone(account_db.get_webauthn_credential(credential_id))


if __name__ == '__main__':
    unittest.main()