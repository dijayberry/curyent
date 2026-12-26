import base64
import io
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

import templates.account.acc as account_module
import templates.account.db as account_db
import templates.account.whatsapp as sms_module


def b64url(value):
    return base64.urlsafe_b64encode(value).decode('ascii').rstrip('=')


class WebAuthnFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path_patch = patch.object(account_db, 'DB_PATH', str(Path(self.temp_dir.name) / 'curyent.db'))
        self.db_path_patch.start()
        self.addCleanup(self.db_path_patch.stop)
        self.addCleanup(self.temp_dir.cleanup)
        account_db.init_db()

        self.env_patch = patch.dict(os.environ, {
            'WEBAUTHN_RP_ID': 'localhost',
            'WEBAUTHN_ORIGIN': 'http://localhost:5000',
            'SECRET_KEY': 'test-only-secret',
        })
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

        app = Flask(__name__)
        app.secret_key = 'test-only-secret'
        app.register_blueprint(account_module.account_bp)

        @app.route('/')
        def home():
            return 'home'

        self.client = app.test_client()

    def test_registration_requires_verified_ticket_for_every_role_route(self):
        paths = [
            '/account/client', '/account/djs', '/account/venue',
            '/account/photographer', '/account/tents', '/account/caterer',
        ]
        for index, path in enumerate(paths):
            with self.subTest(path=path):
                response = self.client.post(path, data={
                    'username': f'user{index}',
                    'email': f'user{index}@example.com',
                })
                self.assertEqual(response.status_code, 403)

        conn = account_db.get_db()
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM users').fetchone()[0], 0)
        conn.close()

    def test_database_helper_rejects_registration_without_passkey_ticket(self):
        user_id = account_db.register_user('bypass', 'bypass@example.com', 'long-password', 'client')
        self.assertIsNone(user_id)
        conn = account_db.get_db()
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM users').fetchone()[0], 0)
        conn.close()

    def test_legacy_registration_otp_endpoints_are_disabled(self):
        self.assertEqual(self.client.post('/api/prepare-otp', json={'phone': '712345678'}).status_code, 410)
        with self.client.session_transaction() as session:
            session['otp_verified'] = True
        self.assertEqual(self.client.post('/api/complete-registration', json={'username': 'old'}).status_code, 410)

    def test_registration_options_and_verification_use_expected_site(self):
        options_response = self.client.post('/api/webauthn/register/options', json={
            'username': 'passkeyuser',
            'email': 'passkey@example.com',
            'registration_path': '/account/client',
        })
        self.assertEqual(options_response.status_code, 200, options_response.json)
        ticket = options_response.json['ticket']
        public_key = options_response.json['publicKey']
        self.assertEqual(public_key['authenticatorSelection']['residentKey'], 'required')
        self.assertEqual(public_key['authenticatorSelection']['userVerification'], 'required')

        pending = account_db.get_webauthn_registration_challenge(ticket)
        self.assertEqual(pending['registration_path'], '/account/client')
        credential_id = b'test-credential-id'
        verification = SimpleNamespace(
            credential_id=credential_id,
            credential_public_key=b'test-public-key',
            sign_count=0,
        )
        with patch('webauthn.verify_registration_response', return_value=verification) as verifier:
            response = self.client.post('/api/webauthn/register/verify', json={
                'ticket': ticket,
                'credential': {
                    'id': b64url(credential_id),
                    'rawId': b64url(credential_id),
                    'type': 'public-key',
                    'response': {'transports': ['internal']},
                },
            })

        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['success'])
        self.assertEqual(verifier.call_args.kwargs['expected_rp_id'], 'localhost')
        self.assertEqual(verifier.call_args.kwargs['expected_origin'], 'http://localhost:5000')
        self.assertTrue(account_db.validate_webauthn_registration(
            ticket, 'passkeyuser', 'passkey@example.com', '/account/client',
        ))

        user_id = account_db.register_user(
            'passkeyuser', 'passkey@example.com', 'long-password', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
        )
        self.assertIsNotNone(user_id)
        self.assertEqual(account_db.get_webauthn_credential(credential_id)['transports'], '["internal"]')

    def test_failed_registration_verification_never_authorizes_account_creation(self):
        options_response = self.client.post('/api/webauthn/register/options', json={
            'username': 'unverified',
            'email': 'unverified@example.com',
            'registration_path': '/account/client',
        })
        ticket = options_response.json['ticket']
        with patch('webauthn.verify_registration_response', side_effect=ValueError('bad signature')):
            response = self.client.post('/api/webauthn/register/verify', json={
                'ticket': ticket,
                'credential': {'id': 'bad', 'rawId': 'bad', 'type': 'public-key', 'response': {}},
            })

        self.assertEqual(response.status_code, 400)
        self.assertFalse(account_db.validate_webauthn_registration(
            ticket, 'unverified', 'unverified@example.com', '/account/client',
        ))
        self.assertIsNone(account_db.register_user(
            'unverified', 'unverified@example.com', 'long-password', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
        ))

    def test_verified_ticket_saves_credential_atomically_and_is_one_time(self):
        ticket = 'ticket-valid'
        account_db.save_webauthn_registration_challenge(
            ticket, b'challenge', b'user-handle', 'newuser', 'new@example.com',
            '/account/client', time.time() + 300,
        )
        self.assertTrue(account_db.mark_webauthn_registration_verified(
            ticket, b'credential-id', b'public-key', 0, '[]',
        ))
        self.assertTrue(account_db.validate_webauthn_registration(
            ticket, 'newuser', 'new@example.com', '/account/client',
        ))

        user_id = account_db.register_user(
            'newuser', 'new@example.com', 'long-password', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
        )
        self.assertIsNotNone(user_id)
        self.assertIsNone(account_db.get_webauthn_registration_challenge(ticket))

        credential = account_db.get_webauthn_credential(b'credential-id')
        self.assertEqual(credential['user_id'], user_id)
        self.assertEqual(credential['credential_public_key'], b'public-key')
        self.assertIsNone(account_db.register_user(
            'anotheruser', 'another@example.com', 'long-password', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
        ))

    def test_expired_or_mismatched_ticket_cannot_register(self):
        ticket = 'ticket-expired'
        account_db.save_webauthn_registration_challenge(
            ticket, b'challenge', b'user-handle', 'validuser', 'valid@example.com',
            '/account/client', time.time() - 1,
        )
        self.assertFalse(account_db.validate_webauthn_registration(
            ticket, 'validuser', 'valid@example.com', '/account/client',
        ))
        self.assertIsNone(account_db.register_user(
            'validuser', 'valid@example.com', 'long-password', 'client',
            webauthn_ticket=ticket, registration_path='/account/client',
        ))

        active_ticket = 'ticket-path-mismatch'
        account_db.save_webauthn_registration_challenge(
            active_ticket, b'challenge', b'user-handle-2', 'validuser', 'valid@example.com',
            '/account/client', time.time() + 300,
        )
        account_db.mark_webauthn_registration_verified(
            active_ticket, b'credential-2', b'public-key-2', 0, '[]',
        )
        self.assertIsNone(account_db.register_user(
            'validuser', 'valid@example.com', 'long-password', 'client',
            webauthn_ticket=active_ticket, registration_path='/account/djs',
        ))

    def test_passkey_sign_in_verifies_and_consumes_challenge(self):
        conn = account_db.get_db()
        cursor = conn.execute('''
            INSERT INTO users (username, email, password, role)
            VALUES (?, ?, ?, ?)
        ''', ('member', 'member@example.com', 'password-hash', 'client'))
        user_id = cursor.lastrowid
        credential_id = b'credential-id'
        user_handle = b'member-handle'
        conn.execute('''
            INSERT INTO webauthn_credentials
                (user_id, credential_id, credential_public_key, user_handle, sign_count, transports)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, credential_id, b'public-key', user_handle, 0, '[]'))
        conn.commit()
        conn.close()

        options_response = self.client.post('/api/webauthn/authentication/options', json={})
        self.assertEqual(options_response.status_code, 200)
        ticket = options_response.json['ticket']
        credential = {
            'id': b64url(credential_id),
            'rawId': b64url(credential_id),
            'type': 'public-key',
            'response': {'userHandle': b64url(user_handle)},
        }
        verification = SimpleNamespace(credential_id=credential_id, new_sign_count=1)
        with patch('webauthn.verify_authentication_response', return_value=verification) as verifier:
            response = self.client.post('/api/webauthn/authentication/verify', json={
                'ticket': ticket,
                'credential': credential,
            })

        self.assertTrue(verifier.called)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertTrue(response.json['success'])
        verifier.assert_called_once()
        self.assertEqual(verifier.call_args.kwargs['expected_rp_id'], 'localhost')
        self.assertEqual(verifier.call_args.kwargs['expected_origin'], 'http://localhost:5000')
        with self.client.session_transaction() as session:
            self.assertEqual(session['user_id'], user_id)
            self.assertEqual(session['username'], 'member')
        self.assertIsNone(account_db.get_webauthn_authentication_challenge(ticket))
        self.assertEqual(account_db.get_webauthn_credential(credential_id)['sign_count'], 1)
        replay = self.client.post('/api/webauthn/authentication/verify', json={
            'ticket': ticket,
            'credential': credential,
        })
        self.assertEqual(replay.status_code, 400)

    def test_sms_failure_does_not_return_or_log_otp_or_phone(self):
        output = io.StringIO()
        with patch.object(sms_module, 'AFRICASTALKING_API_KEY', ''), \
                patch.object(sms_module, 'sms', None), redirect_stdout(output):
            result = sms_module.send_whatsapp_otp('+254700123456', '481205')

        self.assertFalse(result['success'])
        self.assertNotIn('481205', result['message'])
        self.assertNotIn('481205', output.getvalue())
        self.assertNotIn('+254700123456', output.getvalue())


if __name__ == '__main__':
    unittest.main()