import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from flask import Flask

import templates.account.db as main_db
import templates.admin.admin as admin_module
import templates.book.book as book_module


class B2CPayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_patches = [
            patch.object(main_db, 'DB_PATH', os.path.join(self.temp_dir.name, 'curyent.db')),
            patch.object(book_module, 'BOOK_DB_PATH', os.path.join(self.temp_dir.name, 'booking.db')),
        ]
        for db_patch in self.db_patches:
            db_patch.start()
            self.addCleanup(db_patch.stop)

        main_db.init_db()
        conn = main_db.get_db()
        cursor = conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password, role, phone) VALUES (?, ?, ?, ?, ?)',
            ('client', 'client@example.com', 'password', 'client', '0712345678'),
        )
        self.booker_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO users (username, email, password, role, phone) VALUES (?, ?, ?, ?, ?)',
            ('provider', 'provider@example.com', 'password', 'photographer', '0712345679'),
        )
        self.provider_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO users (username, email, password, role, phone) VALUES (?, ?, ?, ?, ?)',
            ('outsider', 'outsider@example.com', 'password', 'client', '0712345680'),
        )
        self.outsider_id = cursor.lastrowid
        conn.commit()
        conn.close()

        book_module.ensure_book_db_initialized()
        conn = book_module.get_book_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO bookings (
                booker_id, booked_id, booked_role, daily_rate, billable_days,
                charging_fee, total_amount, status, approval_status, payout_status,
                celebration_title
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            self.booker_id, self.provider_id, 'photographer', 1000, 3,
            2400, 5400, 'paid', 'approved', 'scheduled_for_event', 'Three-day event',
        ))
        self.booking_id = cursor.lastrowid
        conn.commit()
        conn.close()

        app = Flask(__name__)
        app.secret_key = 'test-secret'
        app.register_blueprint(book_module.book_bp)
        app.register_blueprint(admin_module.admin_bp)
        self.client = app.test_client()

    def set_user(self, user_id):
        with self.client.session_transaction() as user_session:
            user_session['user_id'] = user_id

    def set_payout_state(self, status):
        conn = book_module.get_book_db()
        conn.execute('UPDATE bookings SET payout_status = ? WHERE id = ?', (status, self.booking_id))
        conn.commit()
        conn.close()

    def set_admin(self):
        with self.client.session_transaction() as user_session:
            user_session['admin_authenticated'] = True

    def payout_status(self):
        conn = book_module.get_book_db()
        row = conn.execute(
            'SELECT payout_status, payout_at FROM bookings WHERE id = ?',
            (self.booking_id,),
        ).fetchone()
        conn.close()
        return dict(row)

    def payout_callback(self, result_code=0, amount=3000, receipt='B2CPAYOUT123'):
        parameters = []
        if amount is not None:
            parameters.append({'Key': 'TransactionAmount', 'Value': amount})
        if receipt is not None:
            parameters.append({'Key': 'TransactionReceipt', 'Value': receipt})
        return {
            'Result': {
                'ResultCode': result_code,
                'ResultDesc': 'Completed' if result_code == 0 else 'Failed',
                'ConversationID': 'conversation-test',
                'OriginatorConversationID': 'originator-test',
                'TransactionID': receipt,
                'ResultParameters': {'ResultParameter': parameters},
            }
        }

    def test_unrelated_user_cannot_initiate_provider_payout(self):
        self.set_user(self.outsider_id)

        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout') as initiate:
            response = self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        self.assertEqual(response.status_code, 403)
        initiate.assert_not_called()
        self.assertEqual(self.payout_status()['payout_status'], 'scheduled_for_event')

    def test_accepted_payout_uses_saved_multi_day_amount_and_waits_for_callback(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'conversation_id': 'conversation-test',
            'originator_conversation_id': 'originator-test',
        }) as initiate:
            response = self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        self.assertEqual(response.status_code, 202, response.get_json())
        initiate.assert_called_once()
        self.assertEqual(initiate.call_args.kwargs['amount'], 3000)
        self.assertEqual(self.payout_status()['payout_status'], 'processing')
        self.assertIsNone(self.payout_status()['payout_at'])

    def test_simulated_payout_is_not_marked_paid(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': False,
            'simulated': True,
            'message': 'M-Pesa is not configured',
        }):
            response = self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        self.assertEqual(response.status_code, 503, response.get_json())
        self.assertEqual(self.payout_status()['payout_status'], 'pending_retry')

    def test_accepted_response_without_tracking_ids_requires_review(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'message': 'Accepted without identifiers',
        }):
            response = self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.payout_status()['payout_status'], 'payout_review')

    def test_explicit_safaricom_failure_is_retryable_but_not_paid(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'conversation_id': 'conversation-test',
            'originator_conversation_id': 'originator-test',
        }):
            self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        response = self.client.post(
            '/api/mpesa/callback/b2c/result',
            json=self.payout_callback(result_code=1, amount=None, receipt=None),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.payout_status()['payout_status'], 'payout_failed')
        self.assertIsNone(self.payout_status()['payout_at'])

    def test_successful_callback_marks_matching_payout_paid_once(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'conversation_id': 'conversation-test',
            'originator_conversation_id': 'originator-test',
        }):
            self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        with patch.object(book_module, 'send_payout_notification') as notify, patch.object(
            book_module, 'apply_popularity_bonus', return_value=None
        ), patch.object(book_module.noti_module, 'create_notification'):
            first = self.client.post('/api/mpesa/callback/b2c/result', json=self.payout_callback())
            second = self.client.post('/api/mpesa/callback/b2c/result', json=self.payout_callback())

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.payout_status()['payout_status'], 'paid')
        self.assertIsNotNone(self.payout_status()['payout_at'])
        notify.assert_called_once()

    def test_callback_amount_mismatch_does_not_mark_booking_paid(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'conversation_id': 'conversation-test',
            'originator_conversation_id': 'originator-test',
        }):
            self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        response = self.client.post(
            '/api/mpesa/callback/b2c/result', json=self.payout_callback(amount=1)
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.payout_status()['payout_status'], 'payout_review')
        self.assertIsNone(self.payout_status()['payout_at'])

    def test_unmatched_callback_does_not_mark_booking_paid(self):
        response = self.client.post(
            '/api/mpesa/callback/b2c/result', json=self.payout_callback()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.payout_status()['payout_status'], 'scheduled_for_event')

    def test_timeout_callback_requires_manual_review_not_automatic_retry(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'conversation_id': 'conversation-test',
            'originator_conversation_id': 'originator-test',
        }):
            self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        response = self.client.post('/api/mpesa/callback/b2c/timeout', json={
            'Result': {
                'ConversationID': 'conversation-test',
                'OriginatorConversationID': 'originator-test',
            }
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.payout_status()['payout_status'], 'payout_review')
        self.assertIsNone(self.payout_status()['payout_at'])

    def test_missing_callback_moves_stale_transfer_to_manual_review(self):
        self.set_payout_state('pending_retry')
        self.set_user(self.provider_id)
        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout', return_value={
            'success': True,
            'conversation_id': 'conversation-test',
            'originator_conversation_id': 'originator-test',
        }):
            response = self.client.post(f'/api/booking/{self.booking_id}/process-payout')
        self.assertEqual(response.status_code, 202)

        conn = book_module.get_book_db()
        conn.execute(
            "UPDATE mpesa_b2c_payouts SET created_at = datetime('now', '-30 minutes')"
        )
        conn.commit()
        conn.close()

        self.assertEqual(book_module.mark_stale_payouts_for_review(), 1)
        self.assertEqual(self.payout_status()['payout_status'], 'payout_review')
        self.assertIsNone(self.payout_status()['payout_at'])

        with patch.object(book_module, 'send_payout_notification'), patch.object(
            book_module, 'apply_popularity_bonus', return_value=None
        ), patch.object(book_module.noti_module, 'create_notification'):
            late_callback = self.client.post(
                '/api/mpesa/callback/b2c/result', json=self.payout_callback()
            )

        self.assertEqual(late_callback.status_code, 200)
        self.assertEqual(self.payout_status()['payout_status'], 'paid')
        self.assertIsNotNone(self.payout_status()['payout_at'])

    def test_provider_cannot_manually_bypass_scheduled_payout_time(self):
        self.set_user(self.provider_id)

        with patch.object(book_module.mpesa_module, 'initiate_b2c_payout') as initiate:
            response = self.client.post(f'/api/booking/{self.booking_id}/process-payout')

        self.assertEqual(response.status_code, 400)
        initiate.assert_not_called()
        self.assertEqual(self.payout_status()['payout_status'], 'scheduled_for_event')

    def test_admin_api_cannot_mark_payment_or_payout_paid_or_change_saved_rate(self):
        self.set_admin()
        for update in (
            {'status': 'paid'},
            {'payout_status': 'paid'},
            {'daily_rate': 1},
        ):
            with self.subTest(update=update):
                response = self.client.put(
                    f'/admin/api/bookings/{self.booking_id}', json=update
                )
                self.assertEqual(response.status_code, 400)

        conn = book_module.get_book_db()
        booking = conn.execute(
            'SELECT status, payout_status, daily_rate FROM bookings WHERE id = ?',
            (self.booking_id,),
        ).fetchone()
        conn.close()
        self.assertEqual(tuple(booking), ('paid', 'scheduled_for_event', 1000.0))

    def test_event_end_uses_stored_end_time_in_east_africa_timezone(self):
        event_end = book_module.get_event_end_datetime({
            'event_end_date': '2026-12-27',
            'end_time': '18:30',
        })

        self.assertEqual(event_end.isoformat(), '2026-12-27T18:30:00+03:00')
        self.assertIsNone(book_module.get_event_end_datetime({
            'event_end_date': '2026-12-27',
            'end_time': None,
        }))

    def test_approval_without_event_end_time_is_held_for_review(self):
        conn = book_module.get_book_db()
        conn.execute(
            'UPDATE bookings SET approval_status = ? WHERE id = ?',
            ('requested', self.booking_id),
        )
        conn.commit()
        conn.close()
        self.set_user(self.provider_id)

        response = self.client.post(f'/api/booking/{self.booking_id}/approve-service')

        self.assertEqual(response.status_code, 200)
        self.assertIn('manual review', response.get_json()['message'])
        self.assertEqual(self.payout_status()['payout_status'], 'payout_review')

    def test_b2c_request_response_parsing_stores_safaricom_tracking_ids(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    'ResponseCode': '0',
                    'ConversationID': 'conversation-test',
                    'OriginatorConversationID': 'originator-test',
                }

        with patch.object(book_module.mpesa_module, '_get_access_token', return_value='token'), patch(
            'requests.post', return_value=FakeResponse()
        ) as post:
            result = book_module.mpesa_module._send_b2c_payment(
                '+254712345678', 3000, 'https://example.test/result', 'https://example.test/timeout'
            )

        self.assertTrue(result['success'])
        self.assertEqual(result['conversation_id'], 'conversation-test')
        self.assertEqual(result['originator_conversation_id'], 'originator-test')
        self.assertEqual(post.call_args.kwargs['json']['Amount'], 3000)

    def test_scheduled_cycle_triggers_at_two_hours_and_catches_up_overdue_events(self):
        from templates.book.scheduler import process_due_event_payouts

        conn = book_module.get_book_db()
        conn.execute('''
            UPDATE bookings
            SET approval_status = 'approved', payout_status = 'scheduled_for_event',
                event_end_date = '2026-12-27', end_time = '18:00'
            WHERE id = ?
        ''', (self.booking_id,))
        conn.commit()
        conn.close()

        for now, expected_count in (
            (datetime(2026, 12, 27, 14, 59, tzinfo=book_module.EVENT_TIMEZONE), 0),
            (datetime(2026, 12, 27, 16, 0, tzinfo=book_module.EVENT_TIMEZONE), 1),
            (datetime(2026, 12, 27, 19, 0, tzinfo=book_module.EVENT_TIMEZONE), 1),
        ):
            with self.subTest(now=now), patch.object(
                book_module,
                'initiate_booking_payout',
                return_value=({'payout_status': 'processing'}, 202),
            ) as initiate:
                self.assertEqual(process_due_event_payouts(now), expected_count)
                if expected_count:
                    initiate.assert_called_once_with(self.booking_id, scheduled=True)
                else:
                    initiate.assert_not_called()

        conn = book_module.get_book_db()
        conn.execute('UPDATE bookings SET end_time = NULL WHERE id = ?', (self.booking_id,))
        conn.commit()
        conn.close()
        with patch.object(book_module, 'initiate_booking_payout') as initiate:
            self.assertEqual(process_due_event_payouts(
                datetime(2026, 12, 27, 16, 0, tzinfo=book_module.EVENT_TIMEZONE)
            ), 0)
        initiate.assert_not_called()


if __name__ == '__main__':
    unittest.main()