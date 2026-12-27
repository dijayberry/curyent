"""
M-Pesa payment integration for CURYENT.

Uses mpesa-python-sdk to handle:
  - STK Push (Lipa Na M-Pesa) — customer pays for a booking
  - B2C (Business to Customer) — provider receives payout after service approval
  - STK Push callback — confirms customer payment from M-Pesa

Configuration:
  Set the following environment variables:
    MPESA_CONSUMER_KEY      — Your M-Pesa app Consumer Key
    MPESA_CONSUMER_SECRET   — Your M-Pesa app Consumer Secret
    MPESA_SHORT_CODE        — Your Paybill/Till number
    MPESA_PASSKEY           — Your M-Pesa passkey for STK Push
    MPESA_ENVIRONMENT       — 'sandbox' (default) or 'production'
    MPESA_CALLBACK_URL      — Public URL for STK callback (e.g., https://yourdomain.com/api/mpesa/callback)
"""
import os
import base64
from datetime import datetime

# =========================
# M-Pesa Configuration
# =========================
MPESA_CONSUMER_KEY = os.environ.get('MPESA_CONSUMER_KEY', '')
MPESA_CONSUMER_SECRET = os.environ.get('MPESA_CONSUMER_SECRET', '')
MPESA_SHORT_CODE = os.environ.get('MPESA_SHORT_CODE', '')
MPESA_PASSKEY = os.environ.get('MPESA_PASSKEY', '')
MPESA_ENVIRONMENT = os.environ.get('MPESA_ENVIRONMENT', 'sandbox')
MPESA_CALLBACK_URL = os.environ.get('MPESA_CALLBACK_URL', '')  # Auto-detected at runtime if empty

# B2C initiator credentials (for payouts)
MPESA_B2C_INITIATOR_NAME = os.environ.get('MPESA_B2C_INITIATOR_NAME', '')
MPESA_B2C_SECURITY_CREDENTIAL = os.environ.get('MPESA_B2C_SECURITY_CREDENTIAL', '')

# B2C Command IDs
B2C_COMMAND_BUSINESS_PAYMENT = 'BusinessPayment'
B2C_COMMAND_UTILITY_BILL = 'UtilityBill'
B2C_COMMAND_SALARY_PAYMENT = 'SalaryPayment'


def get_callback_url():
    """
    Get the M-Pesa callback URL.
    Uses the configured URL if set, otherwise auto-detects from the Flask request context.
    """
    if MPESA_CALLBACK_URL:
        return MPESA_CALLBACK_URL

    # Auto-detect from Flask request context
    try:
        from flask import request
        base_url = request.url_root.rstrip('/')
        return base_url + '/api/mpesa/callback'
    except RuntimeError:
        # No request context (e.g., scheduled task) — use the canonical public host
        return 'https://www.curyent.com/api/mpesa/callback'


def is_configured():
    """Check if M-Pesa credentials are properly configured."""
    return (
        MPESA_CONSUMER_KEY and
        MPESA_CONSUMER_SECRET and
        MPESA_SHORT_CODE and
        MPESA_PASSKEY
    )


def normalize_phone_number(phone_number: str) -> str:
    """
    Normalize Kenyan phone numbers to M-Pesa format (2547XXXXXXXX).
    M-Pesa API expects numbers without the '+' prefix.

    Args:
        phone_number: Phone number in any format (e.g., 0712345678, +254712345678, 254712345678)

    Returns:
        str: Phone number in M-Pesa format (e.g., 254712345678)
    """
    # Strip whitespace, plus signs, and dashes
    cleaned = phone_number.strip().replace('+', '').replace('-', '').replace(' ', '')

    # Remove leading zero after country code (e.g., 2540705950970 -> 254705950970)
    if cleaned.startswith('2540'):
        cleaned = '254' + cleaned[4:]

    # If it starts with '07' or '01' (Kenyan local format), convert to 254
    if cleaned.startswith('07') or cleaned.startswith('01'):
        cleaned = '254' + cleaned[1:]
    # If it starts with '254' — already correct
    elif cleaned.startswith('254'):
        pass
    # Otherwise, assume it's a local number and add 254 prefix
    else:
        cleaned = '254' + cleaned

    return cleaned


def _get_access_token():
    """
    Get M-Pesa OAuth access token using requests.
    """
    import requests
    from datetime import datetime

    if MPESA_ENVIRONMENT == 'production':
        base_url = 'https://api.safaricom.co.ke'
    else:
        base_url = 'https://sandbox.safaricom.co.ke'

    credentials = f'{MPESA_CONSUMER_KEY}:{MPESA_CONSUMER_SECRET}'
    encoded_creds = base64.b64encode(credentials.encode()).decode()

    response = requests.get(
        f'{base_url}/oauth/v1/generate?grant_type=client_credentials',
        headers={'Authorization': f'Basic {encoded_creds}'},
        timeout=10
    )

    if response.status_code == 200:
        return response.json().get('access_token')
    else:
        print(f'[M-Pesa] Failed to get access token: {response.text}')
        return None


def _send_stk_push(phone_number, amount, account_reference, transaction_desc, callback_url=None):
    """Send STK Push and return Daraja's request IDs for callback matching."""
    import requests

    try:
        # Get access token
        access_token = _get_access_token()
        if not access_token:
            print('[M-Pesa STK] Failed to get access token')
            return {'success': False, 'message': 'Unable to authenticate with M-Pesa.'}

        if MPESA_ENVIRONMENT == 'production':
            base_url = 'https://api.safaricom.co.ke/mpesa'
        else:
            base_url = 'https://sandbox.safaricom.co.ke/mpesa'

        normalized_phone = normalize_phone_number(phone_number)

        # Generate timestamp and password
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        password_string = f'{MPESA_SHORT_CODE}{MPESA_PASSKEY}{timestamp}'
        password = base64.b64encode(password_string.encode()).decode()

        # Build STK Push payload
        payload = {
            'BusinessShortCode': MPESA_SHORT_CODE,
            'Password': password,
            'Timestamp': timestamp,
            'TransactionType': 'CustomerPayBillOnline',
            'Amount': int(amount),
            'PartyA': normalized_phone,
            'PartyB': MPESA_SHORT_CODE,
            'PhoneNumber': normalized_phone,
            'CallBackURL': callback_url or get_callback_url(),
            'AccountReference': account_reference,
            'TransactionDesc': transaction_desc
        }

        # Send STK Push
        response = requests.post(
            f'{base_url}/stkpush/v1/processrequest',
            json=payload,
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=15
        )
        response.raise_for_status()

        result = response.json()
        checkout_request_id = result.get('CheckoutRequestID')
        merchant_request_id = result.get('MerchantRequestID')
        if str(result.get('ResponseCode', '')) != '0' or not checkout_request_id or not merchant_request_id:
            print(f'[M-Pesa STK] Request rejected: {result.get("ResponseDescription", result.get("errorMessage", "Invalid Daraja response"))}')
            return {
                'success': False,
                'message': result.get('ResponseDescription', result.get('errorMessage', 'M-Pesa rejected the payment request')),
            }

        print('[M-Pesa STK] Push accepted by Daraja.')
        return {
            'success': True,
            'message': result.get('ResponseDescription', 'Payment prompt sent.'),
            'checkout_request_id': checkout_request_id,
            'merchant_request_id': merchant_request_id,
        }

    except Exception as e:
        print(f'[M-Pesa STK] Failed to send STK Push: {str(e)}')
        return {'success': False, 'message': 'Unable to send the M-Pesa payment prompt.'}


def initiate_stk_push(phone_number, amount, account_reference='CURYENT', transaction_desc='Booking Payment',
                      booking_id=None, callback_url=None):
    """
    Initiate an STK Push (Lipa Na M-Pesa) for a booking payment.

    The customer will receive a prompt on their phone to enter M-Pesa PIN
    and complete the payment.

    Args:
        phone_number: Customer's phone number (e.g., 0712345678, +254712345678)
        amount: Payment amount in KES
        account_reference: Reference shown on M-Pesa statement (e.g., booking ID)
        transaction_desc: Description of the transaction
        booking_id: Optional booking ID for tracking

    Returns:
        dict with 'success' and 'message'; successful requests also include
        server-side request IDs used to match the asynchronous callback.
    """
    if not is_configured():
        print('[M-Pesa STK] Not configured — skipping STK Push (set your credentials)')
        return {
            'success': True,
            'message': 'M-Pesa not configured — payment simulated in development mode',
            'simulated': True
        }

    normalized_phone = normalize_phone_number(phone_number)
    print(f'[M-Pesa STK] Initiating STK Push for {normalized_phone}, amount: KES {amount}')

    result = _send_stk_push(phone_number, amount, account_reference, transaction_desc, callback_url=callback_url)
    if not result.get('success'):
        return result

    return {
        **result,
        'message': 'M-Pesa accepted the payment request. Enter your PIN on your phone to complete payment.',
        'phone': normalized_phone,
        'amount': amount,
    }


def _send_b2c_payment(recipient_phone, amount, result_url, queue_time_url, command_id=B2C_COMMAND_BUSINESS_PAYMENT, occasion='Service Payout'):
    """Submit a B2C payout request and return Daraja's request identifiers."""
    import requests

    try:
        access_token = _get_access_token()
    except Exception:
        access_token = None
    if not access_token:
        return {'success': False, 'retryable': True, 'message': 'Unable to authenticate with M-Pesa.'}

    if MPESA_ENVIRONMENT == 'production':
        base_url = 'https://api.safaricom.co.ke/mpesa'
    else:
        base_url = 'https://sandbox.safaricom.co.ke/mpesa'

    payload = {
        'InitiatorName': MPESA_B2C_INITIATOR_NAME,
        'SecurityCredential': MPESA_B2C_SECURITY_CREDENTIAL,
        'CommandID': command_id,
        'Amount': int(amount),
        'PartyA': MPESA_SHORT_CODE,
        'PartyB': normalize_phone_number(recipient_phone),
        'Remarks': occasion,
        'QueueTimeOutURL': queue_time_url,
        'ResultURL': result_url,
        'Occasion': occasion
    }

    try:
        response = requests.post(
            f'{base_url}/b2c/v1/paymentrequest',
            json=payload,
            headers={'Authorization': f'Bearer {access_token}'},
            timeout=15
        )
        response.raise_for_status()
        result = response.json()
    except requests.RequestException:
        return {
            'success': False,
            'uncertain': True,
            'message': 'M-Pesa did not return a confirmed payout request response. Check the transaction status before retrying.',
        }
    except ValueError:
        return {
            'success': False,
            'uncertain': True,
            'message': 'M-Pesa returned an unreadable payout response. Check the transaction status before retrying.',
        }

    conversation_id = result.get('ConversationID')
    originator_conversation_id = result.get('OriginatorConversationID')
    if str(result.get('ResponseCode', '')) == '0':
        if not conversation_id or not originator_conversation_id:
            return {
                'success': False,
                'uncertain': True,
                'message': 'M-Pesa accepted a payout request without returning its tracking IDs. Check the transaction status before retrying.',
            }
    else:
        return {
            'success': False,
            'retryable': True,
            'message': result.get('ResponseDescription', result.get('errorMessage', 'M-Pesa rejected the payout request.')),
        }

    return {
        'success': True,
        'message': 'M-Pesa accepted the payout request; awaiting the result callback.',
        'conversation_id': str(conversation_id),
        'originator_conversation_id': str(originator_conversation_id),
    }


def initiate_b2c_payout(recipient_phone, amount, result_url=None, queue_time_url=None, occasion='Service Payout'):
    """
    Initiate a B2C (Business to Customer) payout to a provider.

    Used to pay service providers after their service is approved.

    Args:
        recipient_phone: Provider's phone number
        amount: Payout amount in KES
        result_url: URL to receive result callback
        queue_time_url: URL to receive timeout callback
        occasion: Description of the payout

    Returns:
        dict with 'success' (bool) and 'message' (str)
    """
    if not is_configured():
        return {
            'success': False,
            'message': 'M-Pesa not configured — payout simulated in development mode',
            'simulated': True
        }

    if (
        not MPESA_B2C_INITIATOR_NAME
        or MPESA_B2C_INITIATOR_NAME == 'YOUR_B2C_INITIATOR'
        or not MPESA_B2C_SECURITY_CREDENTIAL
    ):
        return {
            'success': False,
            'message': 'B2C payout credentials are incomplete; no payout request was sent.',
            'simulated': True
        }

    normalized_phone = normalize_phone_number(recipient_phone)

    if result_url is None:
        result_url = f'{get_callback_url()}/b2c/result'
    if queue_time_url is None:
        queue_time_url = f'{get_callback_url()}/b2c/timeout'

    result = _send_b2c_payment(
        recipient_phone,
        amount,
        result_url,
        queue_time_url,
        B2C_COMMAND_BUSINESS_PAYMENT,
        occasion,
    )
    return {**result, 'phone': normalized_phone, 'amount': amount}


def handle_stk_callback(data):
    """Parse the nested Daraja STK Push callback payload."""
    if not isinstance(data, dict):
        return {'valid': False, 'message': 'Callback body must be a JSON object'}

    body = data.get('Body')
    callback = body.get('stkCallback') if isinstance(body, dict) else None
    if not isinstance(callback, dict):
        return {'valid': False, 'message': 'Missing Body.stkCallback'}

    checkout_request_id = callback.get('CheckoutRequestID')
    merchant_request_id = callback.get('MerchantRequestID')
    try:
        result_code = int(callback['ResultCode'])
    except (KeyError, TypeError, ValueError):
        return {'valid': False, 'message': 'Missing or invalid STK result code'}

    metadata = callback.get('CallbackMetadata')
    items = metadata.get('Item', []) if isinstance(metadata, dict) else []
    details = {
        item.get('Name'): item.get('Value')
        for item in items
        if isinstance(item, dict) and item.get('Name')
    } if isinstance(items, list) else {}

    if not checkout_request_id or not merchant_request_id:
        return {'valid': False, 'message': 'Missing STK request identifiers'}

    return {
        'valid': True,
        'success': result_code == 0,
        'result_code': result_code,
        'result_desc': str(callback.get('ResultDesc', '')),
        'checkout_request_id': str(checkout_request_id),
        'merchant_request_id': str(merchant_request_id),
        'amount': details.get('Amount'),
        'receipt_number': details.get('MpesaReceiptNumber'),
        'transaction_date': details.get('TransactionDate'),
        'phone_number': details.get('PhoneNumber'),
    }


def handle_b2c_result_callback(data):
    """Validate and normalize Daraja's nested B2C result callback."""
    if not isinstance(data, dict):
        return {'valid': False, 'message': 'Callback body must be a JSON object'}

    result = data.get('Result')
    if not isinstance(result, dict):
        return {'valid': False, 'message': 'Missing Result object'}

    try:
        result_code = int(result['ResultCode'])
    except (KeyError, TypeError, ValueError):
        return {'valid': False, 'message': 'Missing or invalid B2C result code'}

    conversation_id = result.get('ConversationID')
    originator_conversation_id = result.get('OriginatorConversationID')
    if not conversation_id or not originator_conversation_id:
        return {'valid': False, 'message': 'Missing B2C request identifiers'}

    result_parameters = result.get('ResultParameters')
    items = result_parameters.get('ResultParameter', []) if isinstance(result_parameters, dict) else []
    details = {
        item.get('Key'): item.get('Value')
        for item in items
        if isinstance(item, dict) and item.get('Key')
    } if isinstance(items, list) else {}

    return {
        'valid': True,
        'success': result_code == 0,
        'result_code': result_code,
        'result_desc': str(result.get('ResultDesc', '')),
        'conversation_id': str(conversation_id),
        'originator_conversation_id': str(originator_conversation_id),
        'transaction_id': str(result.get('TransactionID') or details.get('TransactionReceipt') or ''),
        'receipt_number': str(details.get('TransactionReceipt') or result.get('TransactionID') or ''),
        'amount': details.get('TransactionAmount'),
    }


def handle_b2c_timeout_callback(data):
    """Validate and normalize Daraja's nested B2C timeout callback."""
    if not isinstance(data, dict) or not isinstance(data.get('Result'), dict):
        return {'valid': False, 'message': 'Missing Result object'}

    result = data['Result']
    conversation_id = result.get('ConversationID')
    originator_conversation_id = result.get('OriginatorConversationID')
    if not conversation_id or not originator_conversation_id:
        return {'valid': False, 'message': 'Missing B2C request identifiers'}

    return {
        'valid': True,
        'conversation_id': str(conversation_id),
        'originator_conversation_id': str(originator_conversation_id),
    }
