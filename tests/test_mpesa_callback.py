import os
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

import templates.account.db as main_db
import templates.book.book as book_module


class MpesaCallbackTests(unittest.TestCase):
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
        main_conn = main_db.get_db()
        cursor = main_conn.cursor()
        cursor.execute(
            'INSERT INTO users (username, email, password, role, phone) VALUES (?, ?, ?, ?, ?)',
            ('client', 'client@example.com', 'password', 'client', '0712345678'),
        )
        self.booker_id = cursor.lastrowid
        cursor.execute(
            'INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
            ('provider', 'provider@example.com', 'password', 'photographer'),
        )
        self.provider_id = cursor.lastrowid
        main_conn.commit()
        main_conn.close()

        book_module.ensure_book_db_initialized()
        conn = book_module.get_book_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO bookings (
                booker_id, booked_id, booked_role, daily_rate, charging_fee,
                total_amount, status, celebration_title
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (self.booker_id, self.provider_id, 'photographer', 1000, 800, 1800, 'accepted', 'Test event'))
        self.booking_id = cursor.lastrowid
        cursor.execute('''
            INSERT INTO mpesa_stk_requests (
                checkout_request_id, merchant_request_id, booking_id, expected_amount
            ) VALUES (?, ?, ?, ?)
        ''', ('ws_CO_test', 'merchant_test', self.booking_id, 1800))
        conn.commit()
        conn.close()

        app = Flask(__name__)
        app.secret_key = 'test-secret'
        app.register_blueprint(book_module.book_bp)
        self.client = app.test_client()

    @staticmethod
    def stk_callback(result_code=0, amount=1800, receipt='QAB123XYZ'):
        items = []
        if amount is not None:
            items.append({'Name': 'Amount', 'Value': amount})
        if receipt is not None:
            items.append({'Name': 'MpesaReceiptNumber', 'Value': receipt})
        return {
            'Body': {
                'stkCallback': {
                    'MerchantRequestID': 'merchant_test',
                    'CheckoutRequestID': 'ws_CO_test',
                    'ResultCode': result_code,
                    'ResultDesc': 'The service request is processed successfully.' if result_code == 0 else 'Request cancelled by user.',
                    'CallbackMetadata': {'Item': items},
                }
            }
        }

    def get_booking(self):
        conn = book_module.get_book_db()
        row = conn.execute('SELECT status, approval_status FROM bookings WHERE id = ?', (self.booking_id,)).fetchone()
        conn.close()
        return dict(row)

    def get_payment_request(self):
        conn = book_module.get_book_db()
        row = conn.execute(
            'SELECT status, mpesa_receipt_number, callback_amount FROM mpesa_stk_requests WHERE checkout_request_id = ?',
            ('ws_CO_test',),
        ).fetchone()
        conn.close()
        return dict(row)

    def test_successful_stk_callback_marks_booking_paid_and_notifies_once(self):
        with patch.object(book_module.noti_module, 'create_notification') as notify, patch.object(
            book_module, 'send_payment_approved_notification'
        ) as sms_notify:
            response = self.client.post('/api/mpesa/callback', json=self.stk_callback(amount=1800.0))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_booking(), {'status': 'paid', 'approval_status': 'waiting_for_event'})
        self.assertEqual(self.get_payment_request(), {
            'status': 'paid', 'mpesa_receipt_number': 'QAB123XYZ', 'callback_amount': 1800,
        })
        notify.assert_called_once()
        sms_notify.assert_called_once()

    def test_repeated_success_callback_does_not_repeat_notifications(self):
        with patch.object(book_module.noti_module, 'create_notification') as notify, patch.object(
            book_module, 'send_payment_approved_notification'
        ) as sms_notify:
            first = self.client.post('/api/mpesa/callback', json=self.stk_callback())
            second = self.client.post('/api/mpesa/callback', json=self.stk_callback())

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        notify.assert_called_once()
        sms_notify.assert_called_once()

    def test_failed_stk_callback_does_not_mark_booking_paid(self):
        response = self.client.post('/api/mpesa/callback', json=self.stk_callback(result_code=1032, amount=None, receipt=None))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_booking()['status'], 'accepted')
        self.assertEqual(self.get_payment_request()['status'], 'failed')

    def test_success_callback_with_wrong_amount_does_not_mark_booking_paid(self):
        response = self.client.post('/api/mpesa/callback', json=self.stk_callback(amount=1))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_booking()['status'], 'accepted')
        self.assertEqual(self.get_payment_request()['status'], 'amount_mismatch')

    def test_unmatched_checkout_request_does_not_mark_booking_paid(self):
        callback = self.stk_callback()
        callback['Body']['stkCallback']['CheckoutRequestID'] = 'unknown_checkout'

        response = self.client.post('/api/mpesa/callback', json=callback)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_booking()['status'], 'accepted')

    def test_mismatched_merchant_request_id_is_ignored(self):
        callback = self.stk_callback()
        callback['Body']['stkCallback']['MerchantRequestID'] = 'another_request'

        response = self.client.post('/api/mpesa/callback', json=callback)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_booking()['status'], 'accepted')
        self.assertEqual(self.get_payment_request()['status'], 'pending')

    def test_malformed_callback_is_rejected(self):
        response = self.client.post('/api/mpesa/callback', json={'ResultCode': 0, 'BillNumber': 'CURYENT-1'})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.get_booking()['status'], 'accepted')

    def test_initiated_payment_saves_daraja_request_ids_for_callback(self):
        with self.client.session_transaction() as user_session:
            user_session['user_id'] = self.booker_id

        with patch.object(book_module.mpesa_module, 'initiate_stk_push', return_value={
            'success': True,
            'checkout_request_id': 'ws_CO_new',
            'merchant_request_id': 'merchant_new',
        }):
            response = self.client.post(f'/api/booking/{self.booking_id}/initiate-payment')

        self.assertEqual(response.status_code, 200, response.json)
        self.assertNotIn('checkout_request_id', response.json['payment'])
        self.assertNotIn('merchant_request_id', response.json['payment'])
        conn = book_module.get_book_db()
        saved = conn.execute('''
            SELECT booking_id, expected_amount, status
            FROM mpesa_stk_requests WHERE checkout_request_id = ?
        ''', ('ws_CO_new',)).fetchone()
        conn.close()
        self.assertEqual(dict(saved), {
            'booking_id': self.booking_id,
            'expected_amount': 1800,
            'status': 'pending',
        })


if __name__ == '__main__':
    unittest.main()