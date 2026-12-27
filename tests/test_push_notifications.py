import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from flask import Flask

from templates.notifications import notifications_bp
import templates.notifications.noti as notifications


class PushNotificationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path_patch = patch.object(
            notifications, 'NOTI_DB_PATH', str(Path(self.temp_dir.name) / 'notibase.db')
        )
        self.database_path_patch.start()
        self.addCleanup(self.database_path_patch.stop)
        self.addCleanup(self.temp_dir.cleanup)
        notifications.init_db()

        app = Flask(__name__)
        app.secret_key = 'test-secret'
        app.register_blueprint(notifications_bp)
        self.client = app.test_client()
        with self.client.session_transaction() as user_session:
            user_session['user_id'] = 7

    def make_subscription(self, endpoint='https://fcm.googleapis.com/fcm/send/test-endpoint'):
        return {
            'endpoint': endpoint,
            'keys': {'p256dh': 'public-encryption-key', 'auth': 'auth-secret'},
        }

    def test_push_config_exposes_public_key_only(self):
        with patch.dict(os.environ, {
            'WEBPUSH_VAPID_PUBLIC_KEY': 'public-key',
            'WEBPUSH_VAPID_PRIVATE_KEY': 'private-key',
        }, clear=False):
            response = self.client.get('/api/notifications/push-config')

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json['enabled'])
        self.assertEqual(response.json['public_key'], 'public-key')
        self.assertNotIn('private-key', response.get_data(as_text=True))

    def test_subscription_is_unavailable_without_vapid_configuration(self):
        with patch.dict(os.environ, {
            'WEBPUSH_VAPID_PUBLIC_KEY': '',
            'WEBPUSH_VAPID_PRIVATE_KEY': '',
        }, clear=False):
            response = self.client.post('/api/notifications/push-subscription', json={
                'subscription': self.make_subscription(),
            })

        self.assertEqual(response.status_code, 503)

    def test_subscription_requires_login_and_rejects_untrusted_endpoint(self):
        anonymous_client = self.client.application.test_client()
        self.assertEqual(
            anonymous_client.post('/api/notifications/push-subscription', json={
                'subscription': self.make_subscription(),
            }).status_code,
            401,
        )

        with patch.dict(os.environ, {
            'WEBPUSH_VAPID_PUBLIC_KEY': 'public-key',
            'WEBPUSH_VAPID_PRIVATE_KEY': 'private-key',
        }, clear=False):
            response = self.client.post('/api/notifications/push-subscription', json={
                'subscription': self.make_subscription('https://attacker.example/push'),
            })

        self.assertEqual(response.status_code, 400)
        conn = notifications.get_db()
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM push_subscriptions').fetchone()[0], 0)
        conn.close()

    def test_subscription_is_bound_to_user_and_removable_only_by_owner(self):
        with patch.dict(os.environ, {
            'WEBPUSH_VAPID_PUBLIC_KEY': 'public-key',
            'WEBPUSH_VAPID_PRIVATE_KEY': 'private-key',
        }, clear=False):
            response = self.client.post('/api/notifications/push-subscription', json={
                'subscription': self.make_subscription(),
            })
        self.assertEqual(response.status_code, 200, response.json)

        with self.client.session_transaction() as user_session:
            user_session['user_id'] = 8
        response = self.client.delete('/api/notifications/push-subscription', json={
            'endpoint': self.make_subscription()['endpoint'],
        })
        self.assertEqual(response.status_code, 200)

        conn = notifications.get_db()
        saved = conn.execute('SELECT user_id FROM push_subscriptions').fetchone()
        conn.close()
        self.assertEqual(saved['user_id'], 7)

    def test_create_notification_keeps_in_app_record_when_push_fails(self):
        with patch.object(notifications, 'send_web_push_notification', side_effect=RuntimeError('offline')):
            notification_id = notifications.create_notification(7, 'Booking updated', 'It was accepted.')

        conn = notifications.get_db()
        saved = conn.execute(
            'SELECT title, message, is_read FROM notifications WHERE id = ?', (notification_id,)
        ).fetchone()
        conn.close()
        self.assertEqual(saved['title'], 'Booking updated')
        self.assertEqual(saved['message'], 'It was accepted.')
        self.assertEqual(saved['is_read'], 0)

    def test_push_payload_includes_the_current_unread_count(self):
        with patch.object(notifications, 'send_web_push_notification') as send_push:
            notifications.create_notification(7, 'First', 'Earlier')
            notifications.create_notification(7, 'Latest', 'New update')

        unread_counts = [call.args[1]['unread_count'] for call in send_push.call_args_list]
        self.assertEqual(unread_counts, [1, 2])

    def test_unread_count_endpoint_returns_the_current_users_unread_total(self):
        with patch.object(notifications, 'send_web_push_notification'):
            notifications.create_notification(7, 'Unread one', 'First')
            read_id = notifications.create_notification(7, 'Read', 'Already read')
            notifications.create_notification(8, 'Other user', 'Private')
        notifications.mark_as_read(7, read_id)

        response = self.client.get('/api/notifications/unread-count')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {'success': True, 'unread_count': 1})

    def test_initial_unread_count_load_is_independent_of_notification_list(self):
        template = (Path(__file__).parents[1] / 'templates' / 'notifications' / 'notifications.html').read_text(encoding='utf-8')
        load_start = template.index('async function loadNotifications()')
        count_refresh = template.index('refreshUnreadCount();', load_start)
        notification_list = template.index("fetch('/api/notifications')", load_start)

        self.assertLess(count_refresh, notification_list)

    def test_latest_unread_endpoint_returns_current_users_latest_alert(self):
        with patch.object(notifications, 'send_web_push_notification'):
            notifications.create_notification(7, 'First', 'Earlier')
            latest_id = notifications.create_notification(7, 'Latest', 'New update')
            notifications.create_notification(8, 'Private', 'Other user')

        response = self.client.get('/api/notifications/latest-unread')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['notification']['id'], latest_id)
        self.assertEqual(response.json['notification']['title'], 'Latest')

    def test_expired_push_endpoint_is_removed(self):
        self.assertTrue(notifications.save_push_subscription(7, self.make_subscription()))

        class FakeWebPushException(Exception):
            response = SimpleNamespace(status_code=410)

        fake_webpush = ModuleType('pywebpush')
        fake_webpush.WebPushException = FakeWebPushException
        fake_webpush.webpush = Mock(side_effect=FakeWebPushException())
        fake_vapid = ModuleType('py_vapid')

        class FakeVapid:
            @classmethod
            def from_raw(cls, key):
                return ('vapid-key', key)

        fake_vapid.Vapid = FakeVapid
        with patch.dict(sys.modules, {'pywebpush': fake_webpush, 'py_vapid': fake_vapid}), patch.dict(
            os.environ,
            {
                'WEBPUSH_VAPID_PUBLIC_KEY': 'public-key',
                'WEBPUSH_VAPID_PRIVATE_KEY': 'private-key',
            },
            clear=False,
        ):
            notifications.send_web_push_notification(7, {'title': 'Test', 'body': 'Message'})

        conn = notifications.get_db()
        count = conn.execute('SELECT COUNT(*) FROM push_subscriptions').fetchone()[0]
        conn.close()
        self.assertEqual(count, 0)
        fake_webpush.webpush.assert_called_once()
        self.assertEqual(
            fake_webpush.webpush.call_args.kwargs['vapid_private_key'],
            ('vapid-key', b'private-key'),
        )

    def test_service_worker_sets_the_app_badge_from_push_payload(self):
        service_worker = (Path(__file__).parents[1] / 'static' / 'service-worker.js').read_text(encoding='utf-8')

        self.assertIn('notification.unread_count', service_worker)
        self.assertIn('self.navigator.setAppBadge', service_worker)
        self.assertIn('self.navigator.clearAppBadge', service_worker)


if __name__ == '__main__':
    unittest.main()