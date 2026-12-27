import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROVIDER_REGISTRATION_TEMPLATES = (
    'venue.html',
    'photographer.html',
    'tents.html',
    'caterer.html',
)


class RegistrationFormScriptTests(unittest.TestCase):
    def test_provider_registration_pages_load_profile_and_location_script(self):
        for template_name in PROVIDER_REGISTRATION_TEMPLATES:
            with self.subTest(template=template_name):
                template = (PROJECT_ROOT / 'templates' / 'account' / template_name).read_text(encoding='utf-8')
                self.assertIn('/static/js/registration-profile.js', template)
                self.assertIn('id="profile-picture"', template)
                self.assertIn('id="picture-preview"', template)
                self.assertIn('id="location"', template)
                self.assertIn('id="location-switch"', template)
                self.assertIn('id="gps-btn"', template)


if __name__ == '__main__':
    unittest.main()