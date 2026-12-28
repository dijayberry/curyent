import os
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from werkzeug.security import generate_password_hash

from templates.admin.admin import admin_bp


class AdminAuthenticationTests(unittest.TestCase):
    def setUp(self):
        template_folder = Path(__file__).resolve().parents[1] / 'templates'
        app = Flask(__name__, template_folder=str(template_folder))
        app.secret_key = 'test-secret'
        app.register_blueprint(admin_bp)
        self.client = app.test_client()

    def test_login_uses_private_username_and_password_hash(self):
        password = 'test-only-admin-password'
        with patch.dict(os.environ, {
            'ADMIN_USERNAME': 'site-owner',
            'ADMIN_PASSWORD_HASH': generate_password_hash(password),
        }):
            response = self.client.post('/admin/login', data={
                'username': 'site-owner',
                'password': password,
            })

        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as session:
            self.assertTrue(session.get('admin_authenticated'))

    def test_login_rejects_missing_credentials_and_wrong_username(self):
        with patch.dict(os.environ, {
            'ADMIN_USERNAME': '',
            'ADMIN_PASSWORD_HASH': '',
        }):
            missing_config_response = self.client.post('/admin/login', data={
                'username': 'admin',
                'password': 'test-only-admin-password',
            })

        self.assertEqual(missing_config_response.status_code, 200)
        with patch.dict(os.environ, {
            'ADMIN_USERNAME': 'site-owner',
            'ADMIN_PASSWORD_HASH': generate_password_hash('test-only-admin-password'),
        }):
            wrong_username_response = self.client.post('/admin/login', data={
                'username': 'not-the-admin',
                'password': 'test-only-admin-password',
            })

        self.assertEqual(wrong_username_response.status_code, 200)
        with patch.dict(os.environ, {
            'ADMIN_USERNAME': 'site-owner',
            'ADMIN_PASSWORD_HASH': generate_password_hash('test-only-admin-password'),
        }):
            wrong_password_response = self.client.post('/admin/login', data={
                'username': 'site-owner',
                'password': 'incorrect-password',
            })

        self.assertEqual(wrong_password_response.status_code, 200)
        with self.client.session_transaction() as session:
            self.assertFalse(session.get('admin_authenticated'))


if __name__ == '__main__':
    unittest.main()