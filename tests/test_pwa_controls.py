import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class PwaControlTests(unittest.TestCase):
    def test_profile_has_hidden_uninstall_control_and_dialog(self):
        template = (ROOT / 'templates' / 'profile' / 'profile.html').read_text(encoding='utf-8')

        self.assertIn('id="uninstall-app"', template)
        self.assertIn('Uninstall CURYENT', template)
        self.assertIn('id="push-notifications-toggle"', template)
        self.assertIn('id="push-notifications-status"', template)
        self.assertIn('id="uninstall-dialog"', template)
        self.assertIn('id="uninstall-instructions"', template)
        self.assertIn('/static/js/pwa.js', template)

    def test_pwa_script_hides_install_control_in_installed_mode(self):
        script = (ROOT / 'static' / 'js' / 'pwa.js').read_text(encoding='utf-8')

        self.assertIn("'(display-mode: standalone)'", script)
        self.assertIn('installButton.hidden = isStandalone || wasInstalledThisSession()', script)
        self.assertIn("window.addEventListener('appinstalled', setInstalledState)", script)
        self.assertIn('uninstallButton.hidden = !(isStandalone || wasInstalledThisSession())', script)
        self.assertIn("if (!pushButton || !isStandalone) return", script)
        self.assertIn("Notification.requestPermission()", script)


if __name__ == '__main__':
    unittest.main()