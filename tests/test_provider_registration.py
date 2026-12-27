import io
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask

import templates.account.acc as account_module
import templates.account.db as account_db
import templates.book.book as book_module
import templates.profile.profile as profile_module


class ProviderRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.upload_dir = os.path.join(self.temp_dir.name, 'uploads')

        self.db_patches = [
            patch.object(account_db, 'DB_PATH', os.path.join(self.temp_dir.name, 'curyent.db')),
            patch.object(book_module, 'BOOK_DB_PATH', os.path.join(self.temp_dir.name, 'booking.db')),
            patch.object(profile_module, 'PROBASE_DB_PATH', os.path.join(self.temp_dir.name, 'probase.db')),
            patch.object(account_module, 'REGISTRATION_UPLOAD_DIR', self.upload_dir, create=True),
        ]
        for db_patch in self.db_patches:
            db_patch.start()
            self.addCleanup(db_patch.stop)

        account_db.init_db()
        book_module.ensure_book_db_initialized()
        profile_module.ensure_probase_initialized()

        app = Flask(__name__, template_folder=os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'templates'
        ))
        app.secret_key = 'test-secret'
        app.config['TESTING'] = True
        app.register_blueprint(account_module.account_bp)
        self.app = app
        self.client = app.test_client()

    def _passkey_ticket(self, path, username, email):
        ticket = f'ticket-{username}'
        account_db.save_webauthn_registration_challenge(
            ticket, b'challenge', f'handle-{username}'.encode(), username, email,
            path, time.time() + 300,
        )
        self.assertTrue(account_db.mark_webauthn_registration_verified(
            ticket, f'credential-{username}'.encode(), b'public-key', 0, '[]'
        ))
        return ticket

    def test_provider_signup_saves_profile_picture_and_role_data(self):
        registrations = [
            ('venue', 'venue', {
                'venue_name': 'Sample Hall', 'venue_type': 'indoor', 'capacity': '150',
                'daily_rate': '15000', 'event_description': 'A sample venue',
                'venue_photos': (io.BytesIO(b'venue-photo'), 'venue.png'),
            }),
            ('photographer', 'photographer', {
                'business_name': 'Sample Photos', 'specialization': 'wedding',
                'experience': '5', 'camera_equipment': 'Camera and lenses',
                'photographer_description': 'Sample photography service', 'daily_rate': '12000',
                'portfolio_photos': (io.BytesIO(b'portfolio-photo'), 'portfolio.jpg'),
            }),
            ('tents', 'tent', {
                'business_name': 'Sample Tents', 'tent_sizes': '6x6', 'total_tents': '12',
                'tent_description': 'Sample tent rental service', 'tent_amount': '9000',
                'tent_photos': (io.BytesIO(b'tent-photo'), 'tent.webp'),
            }),
            ('caterer', 'caterer', {
                'business_name': 'Sample Catering', 'cuisine_type': 'kenyan',
                'max_guests': '150', 'min_guests': '10',
                'menu_items': 'Sample menu', 'caterer_description': 'Sample catering service',
                'daily_rate': '18000',
                'food_photos': (io.BytesIO(b'food-photo'), 'food.gif'),
            }),
        ]
        gallery_fields = {
            'venue': ('venue_photos', 'Venue photo'),
            'photographer': ('portfolio_photos', 'Photography portfolio'),
            'tent': ('tent_photos', 'Tent photo'),
            'caterer': ('food_photos', 'Food photo'),
        }
        profile_tables = {
            'venue': 'event_venues',
            'photographer': 'photographer_profiles',
            'tent': 'tent_inventory',
            'caterer': 'caterer_profiles',
        }

        for index, (path_name, role, role_fields) in enumerate(registrations):
            with self.subTest(role=role):
                username = f'provider{index}'
                email = f'{username}@example.com'
                route = f'/account/{path_name}'
                form_data = {
                    'username': username,
                    'email': email,
                    'password': 'test-password',
                    'confirm_password': 'test-password',
                    'phone': '712345678',
                    'location': 'Nairobi',
                    'national_id': f'ID{index}',
                    'webauthn_ticket': self._passkey_ticket(route, username, email),
                    **role_fields,
                    'profile_picture': (io.BytesIO(b'fake-image-bytes'), 'avatar.png'),
                }

                # Each signup scenario represents a separate browser profile.
                client = self.app.test_client()
                response = client.post(route, data=form_data, content_type='multipart/form-data')

                self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
                self.assertTrue(response.json['success'])
                user = account_db.get_user_by_username(username)
                self.assertIsNotNone(user)

                if role == 'venue':
                    full_profile = profile_module.get_user_profile(user['id'])
                    self.assertEqual(full_profile['role_data']['venue_name'], 'Sample Hall')
                    profile_module.update_user_profile(user['id'], {'daily_rate': '17000'})
                    full_profile = profile_module.get_user_profile(user['id'])
                    self.assertEqual(full_profile['role_data']['daily_rate'], 17000)

                self.assertTrue(user['profile_image'])
                self.assertTrue(os.path.isfile(os.path.join(
                    self.upload_dir, os.path.basename(user['profile_image'])
                )))
                conn = account_db.get_db()
                profile = conn.execute(
                    f'SELECT * FROM {profile_tables[role]} WHERE user_id = ?', (user['id'],)
                ).fetchone()
                conn.close()
                self.assertIsNotNone(profile)
                if role == 'caterer':
                    self.assertIsNone(profile['per_person_rate'])
                    self.assertEqual(profile['daily_rate'], 18000)
                posts = profile_module.get_posts_for_user(user['id'])
                self.assertEqual(len(posts), 1)
                self.assertEqual(posts[0]['caption'], gallery_fields[role][1])
                self.assertTrue(os.path.isfile(os.path.join(
                    self.upload_dir, os.path.basename(posts[0]['image_path'])
                )))

    def test_dj_signup_saves_the_preview_total_from_verified_equipment(self):
        username = 'sample-dj'
        email = f'{username}@example.com'
        route = '/account/djs'
        form_data = {
            'username': username,
            'email': email,
            'password': 'test-password',
            'confirm_password': 'test-password',
            'phone': '712345678',
            'location': 'Nairobi',
            'national_id': 'DJ-ID',
            'daily_rate': '10000',
            'equipment_pc': 'on',
            'pc_model': 'Detected computer',
            'equipment_mixer': 'on',
            'mixer_image': (io.BytesIO(b'mixer-photo'), 'mixer.jpg'),
            'equipment_speakers': 'on',
            'webauthn_ticket': self._passkey_ticket(route, username, email),
        }

        response = self.client.post(route, data=form_data, content_type='multipart/form-data')

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        user = account_db.get_user_by_username(username)
        conn = account_db.get_db()
        profile = conn.execute(
            'SELECT total_per_event FROM dj_equipment WHERE user_id = ?', (user['id'],)
        ).fetchone()
        conn.close()
        self.assertEqual(profile['total_per_event'], 13700)

    def test_dj_signup_rejects_invalid_rate_before_creating_account(self):
        for index, rate in enumerate(('-100', 'NaN', 'Infinity', 'not-a-number')):
            with self.subTest(rate=rate):
                username = f'invalid-dj-{index}'
                email = f'{username}@example.com'
                route = '/account/djs'
                response = self.client.post(route, data={
                    'username': username,
                    'email': email,
                    'password': 'test-password',
                    'confirm_password': 'test-password',
                    'phone': '712345678',
                    'location': 'Nairobi',
                    'national_id': f'DJ-ID-{index}',
                    'daily_rate': rate,
                    'equipment_pc': 'on',
                    'webauthn_ticket': self._passkey_ticket(route, username, email),
                }, content_type='multipart/form-data')

                self.assertEqual(response.status_code, 400)
                self.assertIsNone(account_db.get_user_by_username(username))

    def test_dj_preview_uses_the_server_equipment_price_table(self):
        updated_prices = {**account_module.DJ_EQUIPMENT_PRICES, 'equipment_pc': 999}
        with patch.object(account_module, 'DJ_EQUIPMENT_PRICES', updated_prices):
            response = self.client.get('/account/djs')

        self.assertEqual(response.status_code, 200)
        markup = response.get_data(as_text=True)
        self.assertIn('name="equipment_pc" data-value="999"', markup)
        self.assertIn('KES 999', markup)

        script_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            'static', 'js', 'djs.js',
        )
        with open(script_path, encoding='utf-8') as script_file:
            script = script_file.read()
        self.assertIn('function getEquipmentPrice(name)', script)
        self.assertIn("getEquipmentPrice('equipment_pc')", script)

    def test_caterer_signup_form_has_no_per_person_rate_field(self):
        template = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            'templates', 'account', 'caterer.html',
        )
        with open(template, encoding='utf-8') as template_file:
            markup = template_file.read()

        self.assertNotIn('name="per_person_rate"', markup)
        self.assertNotIn('id="per-person-rate"', markup)

    def test_tent_registration_uses_tent_amount_and_shows_inventory_payout_preview(self):
        response = self.client.get('/account/tents')

        self.assertEqual(response.status_code, 200)
        markup = response.get_data(as_text=True)
        self.assertIn('name="tent_amount"', markup)
        self.assertIn('Amount per Tent (KES)', markup)
        self.assertIn('Total payout for all available tents', markup)
        self.assertNotIn('Daily Rate (KES)', markup)

    def test_other_provider_registration_forms_label_daily_amount(self):
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for template_name in ('djs.html', 'venue.html', 'photographer.html', 'caterer.html'):
            with self.subTest(template=template_name):
                with open(os.path.join(project_root, 'templates', 'account', template_name), encoding='utf-8') as template_file:
                    markup = template_file.read()
                self.assertIn('Amount Paid Daily (KES)', markup)
                self.assertNotIn('Daily Rate (KES)', markup)

    def test_tent_signup_saves_tent_amount_and_inventory(self):
        username = 'tent-provider'
        email = f'{username}@example.com'
        route = '/account/tents'
        response = self.client.post(route, data={
            'username': username,
            'email': email,
            'password': 'test-password',
            'confirm_password': 'test-password',
            'phone': '712345678',
            'location': 'Nairobi',
            'national_id': 'TENT-ID',
            'business_name': 'Sample Tents',
            'tent_sizes': '6x6',
            'total_tents': '8',
            'tent_description': 'Sample tent rental service',
            'tent_amount': '2500',
            'webauthn_ticket': self._passkey_ticket(route, username, email),
        }, content_type='multipart/form-data')

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        user = account_db.get_user_by_username(username)
        conn = account_db.get_db()
        profile = conn.execute(
            'SELECT daily_rate, total_tents FROM tent_inventory WHERE user_id = ?', (user['id'],)
        ).fetchone()
        conn.close()
        self.assertEqual(profile['daily_rate'], 2500)
        self.assertEqual(profile['total_tents'], 8)


if __name__ == '__main__':
    unittest.main()