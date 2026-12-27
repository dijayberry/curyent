import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

import templates.account.acc as account_module
import templates.account.db as account_db
import templates.profile.profile as profile_module
from templates.book import mpesa as mpesa_module


class DeviceAccountLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path_patch = patch.object(
            account_db, 'DB_PATH', str(Path(self.temp_dir.name) / 'curyent.db')
        )
        self.db_path_patch.start()
        self.addCleanup(self.db_path_patch.stop)
        account_db.init_db()

        app = Flask(__name__, template_folder=str(Path(__file__).parents[1] / 'templates'))
        app.secret_key = 'test-secret'
        app.register_blueprint(account_module.account_bp)
        app.register_blueprint(profile_module.profile_bp)
        self.client = app.test_client()
        self.device_token = 'D' * 43
        self.device_hash = hashlib.sha256(self.device_token.encode()).hexdigest()
        self.client.set_cookie('curyent_device_id', self.device_token)

    def add_device_accounts(self, count):
        for index in range(count):
            ticket = f'device-ticket-{index}'
            username = f'device-user-{index}'
            email = f'{username}@example.com'
            account_db.save_webauthn_registration_challenge(
                ticket, b'challenge', f'handle-{index}'.encode(), username, email,
                '/account/client', time.time() + 300,
            )
            account_db.mark_webauthn_registration_verified(
                ticket, f'credential-{index}'.encode(), b'public-key', 0, '[]',
            )
            account_db.register_user(
                username, email, 'password-long-enough', 'client',
                webauthn_ticket=ticket, registration_path='/account/client',
                device_hash=self.device_hash,
            )

    @staticmethod
    def stk_callback(checkout='device-checkout', merchant='device-merchant', amount=133,
                     receipt='QAB123XYZ', result_code=0):
        items = []
        if amount is not None:
            items.append({'Name': 'Amount', 'Value': amount})
        if receipt is not None:
            items.append({'Name': 'MpesaReceiptNumber', 'Value': receipt})
        return {'Body': {'stkCallback': {
            'MerchantRequestID': merchant,
            'CheckoutRequestID': checkout,
            'ResultCode': result_code,
            'ResultDesc': 'Processed' if result_code == 0 else 'Cancelled',
            'CallbackMetadata': {'Item': items},
        }}}

    def create_pending_payment(self):
        payment = account_db.create_device_subscription_payment(
            self.device_hash, '+254712345678'
        )
        account_db.set_device_subscription_request(
            payment['payment_id'], 'device-checkout', 'device-merchant', True
        )
        return payment['payment_id']

    def test_new_browser_profile_receives_a_persistent_http_only_cookie(self):
        client = account_module.account_bp
        app = Flask(__name__)
        app.secret_key = 'test-secret'
        app.register_blueprint(client)

        response = app.test_client().get('/api/device-account-status')

        self.assertEqual(response.status_code, 200)
        cookie = response.headers['Set-Cookie']
        self.assertIn('curyent_device_id=', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Lax', cookie)
        self.assertIn('Max-Age=31536000', cookie)

    def test_preexisting_accounts_are_not_counted_for_new_device_tracking(self):
        conn = account_db.get_db()
        conn.execute('''
            INSERT INTO users (username, email, password, role)
            VALUES ('older-user', 'older@example.com', 'password', 'client')
        ''')
        conn.commit()
        conn.close()

        status = account_db.get_device_account_status(self.device_hash)

        self.assertEqual(status['account_count'], 0)
        self.assertTrue(status['can_create_account'])

    def test_signout_returns_to_login_and_keeps_create_account_choice_and_device_profile(self):
        with self.client.session_transaction() as user_session:
            user_session['user_id'] = 27
            user_session['username'] = 'signed-in-user'
        device_cookie = self.client.get_cookie('curyent_device_id').value

        response = self.client.post('/profile/signout')
        login_page = self.client.get(response.location)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/account/logi'))
        self.assertEqual(self.client.get_cookie('curyent_device_id').value, device_cookie)
        self.assertIn('Sign In', login_page.get_data(as_text=True))
        self.assertIn('Create Account', login_page.get_data(as_text=True))
        with self.client.session_transaction() as user_session:
            self.assertNotIn('user_id', user_session)

    def test_first_three_new_accounts_are_free_and_fourth_needs_paid_pass(self):
        self.add_device_accounts(3)

        status = account_db.get_device_account_status(self.device_hash)
        self.assertEqual(status['account_count'], 3)
        self.assertFalse(status['can_create_account'])

        ticket = 'fourth-device-ticket'
        account_db.save_webauthn_registration_challenge(
            ticket, b'challenge', b'fourth-handle', 'fourth-user', 'fourth@example.com',
            '/account/client', time.time() + 300,
        )
        account_db.mark_webauthn_registration_verified(
            ticket, b'fourth-credential', b'public-key', 0, '[]',
        )
        with self.assertRaises(account_db.DeviceAccountLimitError):
            account_db.register_user(
                'fourth-user', 'fourth@example.com', 'password-long-enough', 'client',
                webauthn_ticket=ticket, registration_path='/account/client',
                device_hash=self.device_hash,
            )

        self.assertEqual(account_db.get_device_account_status(self.device_hash)['account_count'], 3)

    def test_verified_payment_grants_thirty_days_and_duplicate_callback_is_idempotent(self):
        self.add_device_accounts(3)
        payment_id = self.create_pending_payment()
        before_callback = time.time()

        first = self.client.post(
            '/api/mpesa/device-subscription/callback', json=self.stk_callback()
        )
        second = self.client.post(
            '/api/mpesa/device-subscription/callback', json=self.stk_callback()
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        status = account_db.get_device_account_status(self.device_hash)
        self.assertTrue(status['can_create_account'])
        self.assertGreaterEqual(status['expires_at'], before_callback + 30 * 24 * 60 * 60)
        self.assertLessEqual(status['expires_at'], time.time() + 30 * 24 * 60 * 60)
        expired_status = account_db.get_device_account_status(
            self.device_hash, now=status['expires_at'] + 1
        )
        self.assertFalse(expired_status['can_create_account'])

        conn = account_db.get_db()
        payment = conn.execute(
            'SELECT status, receipt_number FROM device_subscription_payments WHERE payment_id = ?',
            (payment_id,),
        ).fetchone()
        conn.close()
        self.assertEqual(dict(payment), {'status': 'paid', 'receipt_number': 'QAB123XYZ'})

        ticket = 'paid-device-ticket'
        account_db.save_webauthn_registration_challenge(
            ticket, b'challenge', b'paid-handle', 'paid-user', 'paid@example.com',
            '/account/client', time.time() + 300,
        )
        account_db.mark_webauthn_registration_verified(
            ticket, b'paid-credential', b'public-key', 0, '[]',
        )
        user_id = account_db.register_user(
            'paid-user', 'paid@example.com', 'password-long-enough', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
            device_hash=self.device_hash,
        )
        self.assertIsNotNone(user_id)

    def test_wrong_amount_never_activates_pass(self):
        self.add_device_accounts(3)
        self.create_pending_payment()

        response = self.client.post(
            '/api/mpesa/device-subscription/callback', json=self.stk_callback(amount=132)
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(account_db.get_device_account_status(self.device_hash)['can_create_account'])

    def test_wrong_merchant_request_id_does_not_activate_pass(self):
        self.add_device_accounts(3)
        self.create_pending_payment()

        response = self.client.post(
            '/api/mpesa/device-subscription/callback',
            json=self.stk_callback(merchant='unrelated-merchant'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(account_db.get_device_account_status(self.device_hash)['can_create_account'])

    def test_registration_route_rejects_direct_bypass_after_three_accounts(self):
        self.add_device_accounts(3)

        response = self.client.post('/account/client', data={
            'username': 'bypass-user',
            'email': 'bypass@example.com',
        })

        self.assertEqual(response.status_code, 402)
        self.assertTrue(response.json['subscription_required'])
        self.assertEqual(account_db.get_device_account_status(self.device_hash)['account_count'], 3)

    def test_subscription_start_requires_live_mpesa_and_does_not_simulate_payment(self):
        self.add_device_accounts(3)

        with patch.object(mpesa_module, 'is_configured', return_value=False):
            response = self.client.post(
                '/api/device-subscription/start', json={'phone': '+254712345678'}
            )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.json['success'])
        conn = account_db.get_db()
        payment_count = conn.execute(
            'SELECT COUNT(*) FROM device_subscription_payments'
        ).fetchone()[0]
        conn.close()
        self.assertEqual(payment_count, 0)

    def test_live_subscription_start_requests_exact_amount_and_saves_callback_ids(self):
        self.add_device_accounts(3)
        payment_result = {
            'success': True,
            'checkout_request_id': 'live-device-checkout',
            'merchant_request_id': 'live-device-merchant',
        }
        with patch.object(mpesa_module, 'is_configured', return_value=True), patch.object(
            mpesa_module, 'MPESA_ENVIRONMENT', 'production'
        ), patch.object(mpesa_module, 'initiate_stk_push', return_value=payment_result) as initiate:
            response = self.client.post(
                '/api/device-subscription/start', json={'phone': '+254712345678'}
            )
            repeated = self.client.post(
                '/api/device-subscription/start', json={'phone': '+254712345678'}
            )

        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['pending'])
        self.assertNotIn('checkout_request_id', response.json)
        self.assertNotIn('merchant_request_id', response.json)
        self.assertEqual(repeated.json['payment_id'], response.json['payment_id'])
        initiate.assert_called_once()
        self.assertEqual(initiate.call_args.args[1], 133)
        self.assertEqual(
            initiate.call_args.kwargs['callback_url'],
            'https://localhost/api/mpesa/device-subscription/callback',
        )
        conn = account_db.get_db()
        saved = conn.execute('''
            SELECT expected_amount, checkout_request_id, merchant_request_id, status
            FROM device_subscription_payments WHERE payment_id = ?
        ''', (response.json['payment_id'],)).fetchone()
        conn.close()
        self.assertEqual(dict(saved), {
            'expected_amount': 133,
            'checkout_request_id': 'live-device-checkout',
            'merchant_request_id': 'live-device-merchant',
            'status': 'pending',
        })

    def test_signup_script_requests_payment_before_passkey_and_requires_confirmation(self):
        script = (Path(__file__).parents[1] / 'static' / 'js' / 'registration-webauthn.js').read_text(encoding='utf-8')

        self.assertIn("fetch('/api/device-account-status'", script)
        self.assertIn("fetch('/api/device-subscription/start'", script)
        self.assertIn('window.confirm(', script)
        self.assertLess(script.index('await ensureDeviceAccountCapacity(form)'), script.index("fetch('/api/webauthn/register/options'"))


if __name__ == '__main__':
    unittest.main()