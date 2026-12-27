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
        self.assertIn('navigator.setAppBadge(count)', script)
        self.assertIn("fetch('/api/notifications/unread-count'", script)
        badge_function = script.split('function updateAppBadge', 1)[1].split('function syncAppBadge', 1)[0]
        self.assertIn('if (!isStandalone) return;', badge_function)
        sync_function = script.split('function syncAppBadge', 1)[1].split('var installInstructionsByPlatform', 1)[0]
        self.assertIn('if (!isStandalone || document.visibilityState === \'hidden\') return;', sync_function)

        service_worker = (ROOT / 'static' / 'service-worker.js').read_text(encoding='utf-8')
        self.assertIn("var CACHE_NAME = 'curyent-static-v7';", service_worker)

    def test_unread_notification_count_is_shown_on_home_and_notifications_page(self):
        home_template = (ROOT / 'templates' / 'home' / 'home.html').read_text(encoding='utf-8')
        home_script = (ROOT / 'static' / 'js' / 'home.js').read_text(encoding='utf-8')
        notifications_template = (ROOT / 'templates' / 'notifications' / 'notifications.html').read_text(encoding='utf-8')

        self.assertIn('id="chat-badge-desktop"', home_template)
        self.assertIn('id="chat-badge-mobile"', home_template)
        self.assertIn('id="notif-badge-desktop"', home_template)
        self.assertIn('id="notif-badge-mobile"', home_template)
        self.assertIn("fetch('/api/notifications/unread-count')", home_script)
        self.assertIn('updateBadgeDisplay(notificationBadges, count);', home_script)
        self.assertIn('window.curyentUpdateAppBadge(count)', home_script)
        self.assertIn('id="notif-unread-count"', notifications_template)
        self.assertIn("countEl.textContent = count + ' New';", notifications_template)
        self.assertIn("countEl.style.display = 'inline';", notifications_template)
        self.assertIn('window.curyentUpdateAppBadge(count)', notifications_template)
        self.assertIn('/static/js/pwa.js', notifications_template)


if __name__ == '__main__':
    unittest.main()