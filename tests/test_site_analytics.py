import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import analytics
import templates.account.db as account_db
import templates.admin.admin as admin_module


class SiteAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path_patch = patch.object(
            account_db, 'DB_PATH', str(Path(self.temp_dir.name) / 'curyent.db')
        )
        self.db_path_patch.start()
        self.addCleanup(self.db_path_patch.stop)
        account_db.init_db()

    def test_only_successful_public_html_page_views_are_counted(self):
        self.assertTrue(analytics.should_track_page_view(
            'GET', '/', 200, 'text/html; charset=utf-8', 'Mozilla/5.0 Chrome/120'
        ))
        for request in [
            ('POST', '/', 200, 'text/html', 'Mozilla/5.0'),
            ('GET', '/', 404, 'text/html', 'Mozilla/5.0'),
            ('GET', '/admin/', 200, 'text/html', 'Mozilla/5.0'),
            ('GET', '/api/users-by-role', 200, 'application/json', 'Mozilla/5.0'),
            ('GET', '/static/css/home.css', 200, 'text/css', 'Mozilla/5.0'),
            ('GET', '/account/photographer', 200, 'text/html', 'bingbot/2.0'),
        ]:
            with self.subTest(request=request):
                self.assertFalse(analytics.should_track_page_view(*request))

    def test_tracking_uses_anonymous_cookie_and_reuses_it(self):
        recorded = []
        new_cookie = analytics.record_page_view_request(
            'GET', '/', 200, 'text/html', 'Mozilla/5.0', None, recorded.append
        )

        self.assertIsNotNone(new_cookie)
        self.assertGreaterEqual(len(new_cookie), 20)
        self.assertEqual(recorded, [new_cookie])

        replacement_cookie = analytics.record_page_view_request(
            'GET', '/account/client', 200, 'text/html', 'Mozilla/5.0',
            new_cookie, recorded.append,
        )

        self.assertIsNone(replacement_cookie)
        self.assertEqual(recorded, [new_cookie, new_cookie])

    def test_flask_hook_sets_cookie_once_and_ignores_bot_visits(self):
        from flask import Flask

        app = Flask(__name__)
        app.add_url_rule('/', 'home', lambda: '<html>home</html>')
        recorded = []
        analytics.install_analytics_tracking(app, recorded.append)
        client = app.test_client()

        first_response = client.get('/')
        cookie_header = first_response.headers['Set-Cookie']
        second_response = client.get('/')
        bot_response = client.get('/', headers={'User-Agent': 'Bingbot/2.0'})

        self.assertIn('curyent_analytics_visitor=', cookie_header)
        self.assertIn('HttpOnly', cookie_header)
        self.assertIn('Max-Age=2592000', cookie_header)
        self.assertNotIn('Set-Cookie', second_response.headers)
        self.assertNotIn('Set-Cookie', bot_response.headers)
        self.assertEqual(len(recorded), 2)
        self.assertEqual(recorded[0], recorded[1])

    def test_daily_page_views_unique_visitors_and_registrations_roll_up(self):
        account_db.record_site_page_view('visitor-a', '2026-12-28')
        account_db.record_site_page_view('visitor-a', '2026-12-28')
        account_db.record_site_page_view('visitor-b', '2026-12-28')
        account_db.record_site_page_view('visitor-a', '2026-12-27')

        stats = account_db.get_site_analytics(days=2, today='2026-12-28')

        self.assertEqual(stats['today'], {
            'page_views': 3,
            'unique_visitors': 2,
            'registrations': 0,
        })
        self.assertEqual(stats['period']['page_views'], 4)
        self.assertEqual(stats['period']['unique_visitors'], 2)
        self.assertEqual(stats['conversion_percentage'], 0)
        self.assertEqual(len(stats['days']), 2)

    def test_successful_registration_is_counted_only_after_account_creation(self):
        ticket = 'analytics-registration-ticket'
        account_db.save_webauthn_registration_challenge(
            ticket, b'challenge', b'user-handle', 'analytics-user',
            'analytics@example.com', '/account/client', time.time() + 300,
        )
        account_db.mark_webauthn_registration_verified(
            ticket, b'credential-id', b'public-key', 0, '[]'
        )

        user_id = account_db.register_user(
            'analytics-user', 'analytics@example.com', 'long-password', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
        )
        today = datetime.now(timezone.utc).date().isoformat()
        stats = account_db.get_site_analytics(today=today)

        self.assertIsNotNone(user_id)
        self.assertEqual(stats['today']['registrations'], 1)
        self.assertEqual(stats['period']['registrations'], 1)

    def test_admin_analytics_requires_admin_and_renders_summary(self):
        from flask import Flask

        app = Flask(__name__, template_folder=str(Path(__file__).parents[1] / 'templates'))
        app.secret_key = 'test-secret'
        app.register_blueprint(admin_module.admin_bp)
        client = app.test_client()

        self.assertEqual(client.get('/admin/analytics').status_code, 302)
        account_db.record_site_page_view('admin-report-visitor')
        with client.session_transaction() as session:
            session['admin_authenticated'] = True

        response = client.get('/admin/analytics')

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Visitor Analytics', response.data)
        self.assertIn(b'Successful Registrations', response.data)
        self.assertIn(b'no successful account registrations were recorded', response.data)


if __name__ == '__main__':
    unittest.main()