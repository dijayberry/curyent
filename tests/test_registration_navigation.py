import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import templates.account.acc as account_module
import templates.account.db as account_db
import templates.admin.admin as admin_module
from templates.admin.admin import admin_bp


ROOT = Path(__file__).resolve().parents[1]
REGISTRATION_TEMPLATES = (
    'client.html',
    'djs.html',
    'venue.html',
    'photographer.html',
    'tents.html',
    'caterer.html',
)


class RegistrationNavigationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.account_db_path_patch = patch.object(
            account_db,
            'DB_PATH',
            str(Path(self.temp_dir.name) / 'curyent.db'),
        )
        self.account_db_path_patch.start()
        self.addCleanup(self.account_db_path_patch.stop)
        account_db.init_db()
        self.db_path_patch = patch.object(
            admin_module.admin_db,
            'ADMIN_DB_PATH',
            str(Path(self.temp_dir.name) / 'admin.db'),
        )
        self.db_path_patch.start()
        self.addCleanup(self.db_path_patch.stop)
        admin_module.admin_db.init_db()

        app = Flask(__name__, template_folder=str(ROOT / 'templates'))
        app.secret_key = 'test-secret'
        app.register_blueprint(account_module.account_bp)
        app.register_blueprint(admin_bp)
        self.client = app.test_client()

    def test_all_registration_pages_have_a_top_sign_in_link_and_shared_styles(self):
        for template_name in REGISTRATION_TEMPLATES:
            with self.subTest(template=template_name):
                template = (ROOT / 'templates' / 'account' / template_name).read_text(encoding='utf-8')
                self.assertIn('class="registration-top-actions"', template)
                self.assertIn('class="signin-btn"', template)
                self.assertIn("registration_signin_label|default('Sign In')", template)
                self.assertIn('/static/css/registration.css', template)

    def test_admin_navigation_label_renders_on_registration_page(self):
        admin_module.admin_db.update_config('nav_signin_label', 'Log In')

        response = self.client.get('/account/client')
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('class="signin-btn"', html)
        self.assertIn('Log In', html)


if __name__ == '__main__':
    unittest.main()