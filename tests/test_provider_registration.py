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
                'tent_description': 'Sample tent rental service', 'daily_rate': '9000',
                'tent_photos': (io.BytesIO(b'tent-photo'), 'tent.webp'),
            }),
            ('caterer', 'caterer', {
                'business_name': 'Sample Catering', 'cuisine_type': 'kenyan',
                'per_person_rate': '1000', 'max_guests': '150', 'min_guests': '10',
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

                response = self.client.post(route, data=form_data, content_type='multipart/form-data')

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
                posts = profile_module.get_posts_for_user(user['id'])
                self.assertEqual(len(posts), 1)
                self.assertEqual(posts[0]['caption'], gallery_fields[role][1])
                self.assertTrue(os.path.isfile(os.path.join(
                    self.upload_dir, os.path.basename(posts[0]['image_path'])
                )))


if __name__ == '__main__':
    unittest.main()