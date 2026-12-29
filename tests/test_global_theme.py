import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, render_template

import templates.admin.admin as admin_module
from templates.admin.admin import admin_bp
from seo import DEFAULT_SITE_META_DESCRIPTION, apply_site_meta_description


class GlobalThemeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.admin_db_path = str(Path(self.temp_dir.name) / 'admin.db')
        self.db_path_patch = patch.object(admin_module.admin_db, 'ADMIN_DB_PATH', self.admin_db_path)
        self.db_path_patch.start()
        self.addCleanup(self.db_path_patch.stop)
        admin_module.admin_db.init_db()

        app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        app.secret_key = 'test-secret'
        app.config['TESTING'] = True
        app.register_blueprint(admin_bp)

        @app.route('/theme-test-page')
        def theme_test_page():
            return '<html><head></head><body>Theme test</body></html>'

        @app.route('/page-without-description-test')
        def page_without_description_test():
            return '<html><head><title>Other page</title></head><body>Other page</body></html>'

        @app.route('/home-content-test')
        def home_content_test():
            configs = admin_module.admin_db.get_all_configs()
            ui = {item['key']: item['value'] for items in configs.values() for item in items}
            return render_template('home/home.html', ui=ui, logged_in=False)

        @app.after_request
        def apply_test_site_description(response):
            if response.content_type and 'text/html' in response.content_type:
                description = admin_module.admin_db.get_config('site_meta_description') or DEFAULT_SITE_META_DESCRIPTION
                response.set_data(apply_site_meta_description(response.get_data(as_text=True), description))
            return response

        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['admin_authenticated'] = True

    def test_existing_custom_values_survive_new_setting_migration(self):
        admin_module.admin_db.update_config('color_primary', '#123456')
        conn = admin_module.admin_db.get_db()
        conn.execute("DELETE FROM ui_config WHERE key IN ('color_surface', 'font_family', 'corner_radius')")
        conn.commit()
        conn.close()

        admin_module.admin_db.init_db()

        self.assertEqual(admin_module.admin_db.get_config('color_primary'), '#123456')
        self.assertEqual(admin_module.admin_db.get_config('color_surface'), '#1e293b')
        self.assertEqual(admin_module.admin_db.get_config('font_family'), 'system')
        self.assertEqual(admin_module.admin_db.get_config('corner_radius'), '12')

    def test_public_theme_css_uses_custom_values_and_disables_caching(self):
        admin_module.admin_db.update_config('color_primary', '#12aBcF')
        admin_module.admin_db.update_config('font_family', 'serif')
        admin_module.admin_db.update_config('corner_radius', '4')

        response = self.client.get('/admin/api/public/theme.css')

        self.assertEqual(response.status_code, 200)
        self.assertIn('--curyent-primary: #12aBcF;', response.get_data(as_text=True))
        self.assertIn('--curyent-font-family: Georgia,', response.get_data(as_text=True))
        self.assertIn('--curyent-corner-radius: 4px;', response.get_data(as_text=True))
        self.assertIn('no-store', response.headers['Cache-Control'])

    def test_public_theme_css_falls_back_when_stored_value_is_invalid(self):
        admin_module.admin_db.update_config('color_primary', '#123456; } body { display:none')

        response = self.client.get('/admin/api/public/theme.css')
        css = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('--curyent-primary: #6366f1;', css)
        self.assertNotIn('display:none', css)

    def test_invalid_theme_batch_is_rejected_without_partial_update(self):
        response = self.client.put('/admin/api/ui-config/batch', json={
            'color_primary': '#123456',
            'font_family': 'system; body { display:none',
        })

        self.assertEqual(response.status_code, 400)
        self.assertEqual(admin_module.admin_db.get_config('color_primary'), '#6366f1')

    def test_shared_theme_stylesheets_are_included_on_rendered_pages(self):
        response = self.client.get('/theme-test-page')
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('/static/css/site-theme.css', html)
        self.assertIn('/admin/api/public/theme.css', html)

    def test_admin_ui_exposes_global_font_and_corner_controls(self):
        response = self.client.get('/admin/ui-settings')
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn('id="config_font_family"', html)
        self.assertIn('id="config_corner_radius"', html)
        self.assertIn('global colors, font, and corner style', html)

    def test_site_description_can_be_changed_and_applies_to_all_pages(self):
        settings_response = self.client.get('/admin/ui-settings')
        self.assertIn(b'id="config_site_meta_description"', settings_response.data)

        update_response = self.client.put(
            '/admin/api/ui-config/site_meta_description',
            json={'value': 'A new site description for event planning in Kenya.'},
        )
        public_config_response = self.client.get('/admin/api/public/ui-config')

        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(
            public_config_response.get_json()['site_meta_description'],
            'A new site description for event planning in Kenya.',
        )
        for path in (
            '/home-content-test',
            '/page-without-description-test',
            '/theme-test-page',
            '/admin/ui-settings',
        ):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertIn(
                    b'content="A new site description for event planning in Kenya."',
                    response.data,
                )

    def test_site_description_replaces_existing_tag_and_escapes_markup(self):
        document = '<html><head><meta name="description" content="Old description"></head></html>'

        updated = apply_site_meta_description(document, 'CURYENT <events> & bookings')

        self.assertIn('content="CURYENT &lt;events&gt; &amp; bookings"', updated)
        self.assertNotIn('Old description', updated)
        self.assertEqual(updated.count('name="description"'), 1)

    def test_site_description_rejects_control_characters_and_long_values(self):
        original = admin_module.admin_db.get_config('site_meta_description')
        for value in ('line one\nline two', 'x' * 181):
            with self.subTest(value_length=len(value)):
                response = self.client.put(
                    '/admin/api/ui-config/site_meta_description',
                    json={'value': value},
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(admin_module.admin_db.get_config('site_meta_description'), original)


if __name__ == '__main__':
    unittest.main()