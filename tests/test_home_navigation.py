import unittest
from pathlib import Path

from flask import Flask, render_template


ROOT = Path(__file__).parents[1]


class HomeNavigationTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(ROOT / 'templates'))

    def render_home(self, logged_in):
        with self.app.test_request_context('/'):
            return render_template(
                'home/home.html',
                logged_in=logged_in,
                username='Test User',
                location='',
                profile_image='/static/uploads/test.png',
                title='',
                ui={},
            )

    def test_registered_user_sees_username_and_profile_picture(self):
        page = self.render_home(logged_in=True)

        self.assertEqual(page.count('class="nav-profile-avatar"'), 1)
        self.assertEqual(page.count('src="/static/uploads/test.png" alt=""'), 1)
        self.assertEqual(page.count('<span>Test User</span>'), 1)
        self.assertIn('<li><a href="/profile"><i class="fas fa-user"></i>Profile</a></li>', page)
        self.assertIn('<a href="/profile" class="header-profile-link" aria-label="Test User profile">', page)
        self.assertNotIn('href="/account/logi" class="header-sign-in-link"', page)
        self.assertNotIn('href="/account"><i class="fas fa-user"></i>', page)

    def test_signed_out_user_sees_account_and_sign_in(self):
        page = self.render_home(logged_in=False)

        self.assertIn('href="/account"><i class="fas fa-user"></i>Account</a>', page)
        self.assertIn('href="/account/logi" class="header-sign-in-link"', page)
        self.assertNotIn('<li><a href="/profile"><i class="fas fa-user"></i>Profile</a></li>', page)


if __name__ == '__main__':
    unittest.main()