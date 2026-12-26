import os
import secrets
import africastalking


# =========================
# Africa's Talking SMS Configuration
# =========================
# Africa's Talking sends SMS messages via their API — reliable for Kenyan numbers.
#
# Setup instructions:
#   1. Go to https://africastalking.com and create an account
#   2. Get your API key from the dashboard
#   3. Set the AFRICASTALKING_USERNAME and AFRICASTALKING_API_KEY environment variables
#
# The sender ID "Curyent" may appear as the sender name after it is approved.
#
# Messages are never logged with their phone number or OTP contents.

AFRICASTALKING_USERNAME = os.environ.get('AFRICASTALKING_USERNAME', '')
AFRICASTALKING_API_KEY = os.environ.get('AFRICASTALKING_API_KEY', '')
SMS_SENDER_ID = ''  # Empty uses Africa's Talking default; register 'Curyent' as sender ID later at africastalking.com

# Initialize Africa's Talking
if AFRICASTALKING_USERNAME and AFRICASTALKING_API_KEY:
    africastalking.initialize(username=AFRICASTALKING_USERNAME, api_key=AFRICASTALKING_API_KEY)
    sms = africastalking.SMS
else:
    sms = None


# =========================
# OTP settings
# =========================
OTP_LENGTH = 6
OTP_EXPIRY_SECONDS = 300  # 5 minutes


def generate_otp():
    """Generate a random 6-digit OTP code."""
    return ''.join(str(secrets.randbelow(10)) for _ in range(OTP_LENGTH))


def normalize_phone_number(phone_number: str) -> str:
    """
    Normalize Kenyan phone numbers to international format.
    Converts 07xxxxxxxx or 01xxxxxxxx to +2547xxxxxxxx or +2541xxxxxxxx.

    Args:
        phone_number: Phone number in any format (e.g., 0712345678, +254712345678, 254712345678)

    Returns:
        str: Phone number in international format (e.g., +254712345678)
    """
    # Strip whitespace, plus signs, and dashes
    cleaned = phone_number.strip().replace('+', '').replace('-', '').replace(' ', '')

    # If it starts with '07' or '01' (Kenyan local format), convert to +254
    if cleaned.startswith('07') or cleaned.startswith('01'):
        cleaned = '+254' + cleaned[1:]
    # If it starts with '254' but missing '+', add it
    elif cleaned.startswith('254'):
        cleaned = '+' + cleaned
    # Otherwise, if no '+', assume it's a local number and add +254 prefix
    elif not cleaned.startswith('+'):
        cleaned = '+254' + cleaned

    return cleaned


def _send_via_api(phone_number, message_body):
    """
    Send an SMS message using Africa's Talking API.

    Args:
        phone_number: Recipient phone in international format (e.g., +254712345678)
        message_body: The text message to send

    Returns:
        dict with 'success' (bool) and 'message' (str)
    """
    # Never report success or log message contents when SMS is unavailable.
    if not AFRICASTALKING_API_KEY or sms is None:
        print('[SMS] Africa\'s Talking is not configured; message not sent.')
        return {'success': False, 'message': 'SMS service is not configured.'}

    try:
        # Build send kwargs - only include sender_id if it's set
        send_kwargs = {'sender_id': SMS_SENDER_ID} if SMS_SENDER_ID else {}
        response = sms.send(message_body, [phone_number], **send_kwargs)
        
        # Handle Africa's Talking response format
        if response and 'SMSMessageData' in response:
            msg_data = response['SMSMessageData']
            # Check recipients
            recipients = msg_data.get('Recipients', [])
            if recipients:
                for recipient in recipients:
                    status_code = str(recipient.get('statusCode', ''))
                    if status_code in {'000', '100', '101', '102'}:
                        print('[SMS] Message accepted by provider.')
                        return {'success': True, 'message': 'Message sent via SMS'}
                    else:
                        print('[SMS] Provider did not accept the recipient.')
                        return {'success': False, 'message': 'SMS delivery failed.'}
            print('[SMS] Provider response included no recipient status.')
            return {'success': False, 'message': 'SMS delivery could not be confirmed.'}
        
        # Fallback for other response formats
        if response and 'Recipients' in response:
            for recipient in response['Recipients']:
                if str(recipient.get('statusCode', '')) in {'000', '100', '101', '102'}:
                    print('[SMS] Message accepted by provider.')
                    return {'success': True, 'message': 'Message sent via SMS'}
                else:
                    print('[SMS] Provider did not accept the recipient.')
                    return {'success': False, 'message': 'SMS delivery failed.'}
        
        print('[SMS] Provider returned an unexpected response.')
        return {'success': False, 'message': 'SMS delivery failed.'}

    except Exception:
        print('[SMS] Request to the provider failed.')
        return {'success': False, 'message': 'SMS delivery failed.'}


def send_message(phone_number, message_body):
    """
    Send an SMS message using Africa's Talking API.
    Public helper for use by any module (book.py, acc.py, etc.).

    Args:
        phone_number: Recipient phone number (any format)
        message_body: The text message to send

    Returns:
        dict with 'success' (bool) and 'message' (str)
    """
    # Remove leading zero after country code (e.g., +2540705950970 -> +254705950970)
    if phone_number.startswith('+2540'):
        phone_number = '+254' + phone_number[5:]
    phone_number = normalize_phone_number(phone_number)

    return _send_via_api(phone_number, message_body)


def send_whatsapp_otp(phone_number, otp_code):
    """
    Send OTP via SMS using Africa's Talking API.
    Does not expose the OTP if SMS delivery fails.

    Args:
        phone_number: Recipient phone number (e.g., 0712345678, +254712345678)
        otp_code: The 6-digit OTP code to send

    Returns:
        dict with 'success' (bool) and 'message' (str)
    """
    # Remove leading zero after country code
    if phone_number.startswith('+2540'):
        phone_number = '+254' + phone_number[5:]
    phone_number = normalize_phone_number(phone_number)

    message_body = (
        f'CURYENT Verification\n\n'
        f'Your code: {otp_code}\n\n'
        f'Expires in 5 minutes.\n'
        f'Do not share this code with anyone.'
    )

    result = _send_via_api(phone_number, message_body)

    if result['success']:
        print('[SMS] OTP sent successfully.')
        return result
    print('[SMS] OTP was not delivered.')
    return {'success': False, 'message': 'SMS delivery failed. Check your number or try again later.'}


def verify_otp_code(stored_code, user_input):
    """
    Verify if the user-provided OTP matches the stored code.

    Args:
        stored_code: The OTP code stored in the database
        user_input: The code entered by the user

    Returns:
        bool: True if codes match
    """
    return stored_code.strip() == user_input.strip()
