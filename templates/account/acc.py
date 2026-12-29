from flask import Blueprint, current_app, render_template, jsonify, request, session, redirect, url_for
from functools import wraps
import hashlib
import json
import math
import os
import re
import secrets
import time
from decimal import Decimal, InvalidOperation
import templates.account.db as db
import templates.account.whatsapp as whatsapp

account_bp = Blueprint('account', __name__)
DEVICE_COOKIE_NAME = 'curyent_device_id'
DEVICE_COOKIE_MAX_AGE = 365 * 24 * 60 * 60


@account_bp.context_processor
def inject_registration_ui_settings():
    """Expose the admin-configured Sign In label on account pages."""
    try:
        import templates.admin.admin_db as admin_db
        label = admin_db.get_config('nav_signin_label') or 'Sign In'
    except Exception:
        label = 'Sign In'
    return {'registration_signin_label': label}


REGISTRATION_PATHS = {
    '/account/client', '/account/djs', '/account/venue',
    '/account/photographer', '/account/tents', '/account/caterer',
}
REGISTRATION_UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'static', 'uploads'
)
ALLOWED_REGISTRATION_IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
DJ_EQUIPMENT_PRICES = {
    'equipment_pc': 700,
    'equipment_controller': 800,
    'equipment_mixer': 3000,
    'equipment_speakers': 3000,
    'equipment_generator': 2000,
    'equipment_projector': 2000,
    'equipment_microphones': 1500,
    'equipment_instruments': 2000,
}
DJ_EQUIPMENT_MODEL_FIELDS = {
    'equipment_pc': 'pc_model',
    'equipment_controller': 'controller_model',
    'equipment_projector': 'projector_model',
}
DJ_EQUIPMENT_IMAGE_FIELDS = {
    'equipment_mixer': 'mixer_image',
    'equipment_speakers': 'speakers_image',
    'equipment_generator': 'generator_image',
    'equipment_microphones': 'microphones_image',
    'equipment_instruments': 'instruments_image',
}


def parse_registration_rate(value):
    """Return a finite, positive KES rate or None for invalid input."""
    try:
        amount = Decimal(str(value).strip())
        numeric_amount = float(amount)
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        return None

    if not amount.is_finite() or amount <= 0 or not math.isfinite(numeric_amount):
        return None
    return numeric_amount


def calculate_dj_event_rate(daily_rate, form, files):
    """Match the signup preview by adding selected equipment with submitted evidence."""
    equipment_total = 0
    for equipment_field, price in DJ_EQUIPMENT_PRICES.items():
        if form.get(equipment_field) != 'on':
            continue

        model_field = DJ_EQUIPMENT_MODEL_FIELDS.get(equipment_field)
        if model_field:
            verified = bool(form.get(model_field, '').strip())
        else:
            image_field = DJ_EQUIPMENT_IMAGE_FIELDS[equipment_field]
            verified = any(
                uploaded_file and uploaded_file.filename and
                '.' in uploaded_file.filename and
                uploaded_file.filename.rsplit('.', 1)[1].lower() in ALLOWED_REGISTRATION_IMAGE_EXTENSIONS
                for uploaded_file in files.getlist(image_field)
            )

        if verified:
            equipment_total += price

    return daily_rate + equipment_total


@account_bp.before_app_request
def load_device_profile():
    token = request.cookies.get(DEVICE_COOKIE_NAME, '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{40,64}', token):
        token = secrets.token_urlsafe(32)
        request.environ['curyent.new_device_cookie'] = True
    request.environ['curyent.device_token'] = token
    request.environ['curyent.device_hash'] = hashlib.sha256(token.encode('utf-8')).hexdigest()
    user_id = session.get('user_id')
    if user_id and request.endpoint != 'static' and not db.user_is_active(user_id):
        session.clear()


@account_bp.after_app_request
def save_device_profile_cookie(response):
    if request.environ.get('curyent.new_device_cookie'):
        response.set_cookie(
            DEVICE_COOKIE_NAME,
            request.environ['curyent.device_token'],
            max_age=DEVICE_COOKIE_MAX_AGE,
            httponly=True,
            secure=request.is_secure or current_app.config.get('SESSION_COOKIE_SECURE', False),
            samesite='Lax',
            path='/',
        )
    return response


def require_webauthn_registration(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if request.method != 'POST':
            return view(*args, **kwargs)
        device_hash = request.environ.get('curyent.device_hash')
        request.environ['curyent.registration_device_hash'] = device_hash
        if not db.get_device_account_status(device_hash)['can_create_account']:
            return jsonify({
                'success': False,
                'subscription_required': True,
                'message': 'This browser profile has used its three free accounts. Pay KSh 133 for 30 days to add another account.',
            }), 402
        ticket = request.form.get('webauthn_ticket', '')
        if not db.validate_webauthn_registration(
                ticket, request.form.get('username', '').strip(),
                request.form.get('email', '').strip(), request.path):
            return jsonify({
                'success': False,
                'message': 'Complete passkey verification before creating your account.',
            }), 403
        request.environ['curyent.webauthn_ticket'] = ticket
        try:
            return view(*args, **kwargs)
        except db.DeviceAccountLimitError:
            return jsonify({
                'success': False,
                'subscription_required': True,
                'message': 'This browser profile needs an active KSh 133 monthly pass to add another account.',
            }), 402
    return wrapped


def webauthn_settings():
    return (
        os.environ.get('WEBAUTHN_RP_ID', 'curyent.com').strip(),
        os.environ.get('WEBAUTHN_ORIGIN', 'https://www.curyent.com').rstrip('/'),
    )


def normalize_phone(phone):
    """Normalize phone number to +2547xxxxxxxx or +2541xxxxxxxx format by auto-adding +254 prefix if missing."""
    if not phone:
        return None, 'Phone number is required'
    # Remove any spaces, dashes, or parentheses
    cleaned = re.sub(r'[\s\-\(\)]', '', phone)
    # If it already starts with +254, validate the full format (accepts 7 or 1 prefix)
    if cleaned.startswith('+254'):
        pattern = r'^\+254[71]\d{8}$'
        if re.match(pattern, cleaned):
            return cleaned, 'Valid'
        return None, 'Phone number must be in format +2547xxxxxxxx or +2541xxxxxxxx (e.g., +254712345678)'
    # If it starts with 07, replace with +2547
    if cleaned.startswith('07'):
        cleaned = '+254' + cleaned[1:]
    # If it starts with 01, replace with +2541
    elif cleaned.startswith('01'):
        cleaned = '+254' + cleaned[1:]
    # If it starts with 7 followed by 8 digits, prepend +254
    elif cleaned.startswith('7') and len(cleaned) == 9:
        cleaned = '+254' + cleaned
    # If it starts with 1 followed by 8 digits, prepend +254
    elif cleaned.startswith('1') and len(cleaned) == 9:
        cleaned = '+254' + cleaned
    # If it's 10 digits starting with 7, prepend +254
    elif len(cleaned) == 10 and cleaned[0] == '7':
        cleaned = '+254' + cleaned
    # If it's 10 digits starting with 1, prepend +254
    elif len(cleaned) == 10 and cleaned[0] == '1':
        cleaned = '+254' + cleaned
    else:
        return None, 'Phone number must start with 7 or 1 (e.g., 712345678 or 112345678)'
    # Final validation
    pattern = r'^\+254[71]\d{8}$'
    if re.match(pattern, cleaned):
        return cleaned, 'Valid'
    return None, 'Phone number must be in format +2547xxxxxxxx or +2541xxxxxxxx (e.g., +254712345678)'


def save_registration_uploads(file_key):
    """Save optional image uploads from a registration form and return their public paths."""
    import uuid

    saved_paths = []
    for uploaded_file in request.files.getlist(file_key):
        if not uploaded_file or not uploaded_file.filename:
            continue
        extension = uploaded_file.filename.rsplit('.', 1)[1].lower() if '.' in uploaded_file.filename else ''
        if extension not in ALLOWED_REGISTRATION_IMAGE_EXTENSIONS:
            continue
        os.makedirs(REGISTRATION_UPLOAD_DIR, exist_ok=True)
        filename = f'{uuid.uuid4().hex}.{extension}'
        uploaded_file.save(os.path.join(REGISTRATION_UPLOAD_DIR, filename))
        saved_paths.append(f'/static/uploads/{filename}')
    return saved_paths


def save_registration_photo_posts(user_id, file_key, caption):
    """Add registration gallery images to the user's existing profile posts."""
    paths = save_registration_uploads(file_key)
    if not paths:
        return
    import templates.profile.profile as profile_module
    for path in paths:
        profile_module.add_post(user_id, path, caption)

# Database initialization moved to app startup (curyent.py) to avoid import-time locks
# Call db.init_db() once at startup instead of on import

# Sync users table to other databases so JOIN queries work
def sync_all_dbs():
    """Sync users table to booking.db and probase.db after registration."""
    try:
        import templates.book.book as book_module
        book_module.sync_users_to_book_db()
    except Exception:
        pass
    try:
        import templates.profile.profile as profile_module
        profile_module.sync_users_to_probase_db()
    except Exception:
        pass


@account_bp.route('/account/client', methods=['GET', 'POST'])
@require_webauthn_registration
def client():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        location = request.form.get('location', '').strip()

        # Normalize phone number to +2547xxxxxxxx format
        normalized_phone, phone_msg = normalize_phone(phone)
        if normalized_phone is None:
            return render_template('account/client.html', error=phone_msg)
        phone = normalized_phone

        # Handle profile picture upload
        profile_image = None
        if 'profile_picture' in request.files:
            file = request.files['profile_picture']
            if file and file.filename and file.filename != '':
                allowed = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
                ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
                if ext in allowed:
                    import os
                    import uuid
                    upload_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'static', 'uploads')
                    os.makedirs(upload_dir, exist_ok=True)
                    filename = f"{uuid.uuid4().hex}.{ext}"
                    file.save(os.path.join(upload_dir, filename))
                    profile_image = f"/static/uploads/{filename}"

        # Check if username or email already exists
        if db.username_exists(username):
            return render_template('account/client.html', error='Username already exists')
        if db.email_exists(email):
            return render_template('account/client.html', error='Email already registered')

        # Register user as client (no title for clients)
        user_id = db.register_user(
            username, email, password, 'client', phone, location, profile_image, title=None,
            webauthn_ticket=request.environ.get('curyent.webauthn_ticket'), registration_path=request.path,
            device_hash=request.environ.get('curyent.registration_device_hash'),
        )

        if user_id is None:
            return render_template('account/client.html', error='Failed to register user')

        # Sync users to other databases
        sync_all_dbs()

        # Auto-login after successful registration
        session.clear()
        session['user_id'] = user_id
        session['username'] = username

        # Redirect clients to home page (not profile)
        return redirect(url_for('home'))

    return render_template('account/client.html')


@account_bp.route('/account/djs', methods=['GET', 'POST'])
@require_webauthn_registration
def djs():
    if request.method == 'POST':
        # Collect form data
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        location = request.form.get('location', '').strip()
        national_id = request.form.get('national_id', '').strip()
        daily_rate = parse_registration_rate(request.form.get('daily_rate'))
        if daily_rate is None:
            return jsonify({'success': False, 'message': 'Enter a valid daily rate greater than zero.'}), 400
        
        # Normalize phone number to +2547xxxxxxxx format
        normalized_phone, phone_msg = normalize_phone(phone)
        if normalized_phone is None:
            return jsonify({'success': False, 'message': phone_msg}), 400
        phone = normalized_phone
        
        total_per_event = calculate_dj_event_rate(daily_rate, request.form, request.files)
        
        # Collect equipment model details
        pc_model = request.form.get('pc_model', '').strip()
        controller_model = request.form.get('controller_model', '').strip()
        mixer_model = request.form.get('mixer_model', '').strip()
        speakers_model = request.form.get('speakers_model', '').strip()
        speakers_quantity = request.form.get('speakers_quantity', '').strip()
        generator_model = request.form.get('generator_model', '').strip()
        generator_power = request.form.get('generator_power', '').strip()
        projector_model = request.form.get('projector_model', '').strip()
        microphones_model = request.form.get('microphones_model', '').strip()
        microphones_quantity = request.form.get('microphones_quantity', '').strip()
        instruments_name = request.form.get('instruments_name', '').strip()
        instruments_quantity = request.form.get('instruments_quantity', '').strip()
        
        # Handle file uploads (profile picture and verification images)
        import os
        import uuid

        upload_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'static', 'uploads')
        os.makedirs(upload_dir, exist_ok=True)

        def save_uploaded_file(file_key, allow_multiple=False):
            """Save uploaded file(s) and return path(s)."""
            if file_key not in request.files:
                return None if not allow_multiple else []
            
            if allow_multiple:
                files = request.files.getlist(file_key)
                paths = []
                for file in files:
                    if file and file.filename and file.filename != '':
                        allowed = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
                        ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
                        if ext in allowed:
                            filename = f"{uuid.uuid4().hex}.{ext}"
                            file.save(os.path.join(upload_dir, filename))
                            paths.append(f"/static/uploads/{filename}")
                return paths if paths else []
            else:
                file = request.files[file_key]
                if file and file.filename and file.filename != '':
                    allowed = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
                    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else ''
                    if ext in allowed:
                        filename = f"{uuid.uuid4().hex}.{ext}"
                        file.save(os.path.join(upload_dir, filename))
                        return f"/static/uploads/{filename}"
                return None

        # Handle profile picture upload
        profile_image = save_uploaded_file('profile_picture')
        
        # Handle verification image uploads
        mixer_image = save_uploaded_file('mixer_image')
        speakers_image = save_uploaded_file('speakers_image', allow_multiple=True)
        generator_image = save_uploaded_file('generator_image')
        microphones_image = save_uploaded_file('microphones_image', allow_multiple=True)
        instruments_image = save_uploaded_file('instruments_image', allow_multiple=True)
        
        # Check if username or email already exists
        if db.username_exists(username):
            return jsonify({'success': False, 'message': 'Username already exists'}), 400
        if db.email_exists(email):
            return jsonify({'success': False, 'message': 'Email already registered'}), 400
        
        # Register user with profile image and title
        user_id = db.register_user(
            username, email, password, 'dj', phone, location, profile_image, title='DJ',
            webauthn_ticket=request.environ.get('curyent.webauthn_ticket'), registration_path=request.path,
            device_hash=request.environ.get('curyent.registration_device_hash'),
        )
        
        if user_id is None:
            return jsonify({'success': False, 'message': 'Failed to register user'}), 500
        
        # Save DJ equipment data - total_per_event = daily_rate + equipment_value
        conn = db.get_db()
        cursor = conn.cursor()
        
        # Convert numeric fields safely
        speakers_qty = int(speakers_quantity) if speakers_quantity else None
        generator_pwr = float(generator_power) if generator_power else None
        microphones_qty = int(microphones_quantity) if microphones_quantity else None
        instruments_qty = int(instruments_quantity) if instruments_quantity else None
        
        # Convert lists to JSON strings for storage
        import json
        speakers_image_str = json.dumps(speakers_image) if speakers_image else None
        microphones_image_str = json.dumps(microphones_image) if microphones_image else None
        instruments_image_str = json.dumps(instruments_image) if instruments_image else None
        
        cursor.execute('''
            INSERT INTO dj_equipment (
                user_id, total_per_event, national_id,
                pc_model, controller_model, mixer_model,
                speakers_model, speakers_quantity,
                generator_model, generator_power,
                projector_model,
                microphones_model, microphones_quantity,
                instruments_name, instruments_quantity,
                mixer_image, speakers_image, generator_image, microphones_image, instruments_image
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            user_id, float(total_per_event), national_id,
            pc_model, controller_model, mixer_model,
            speakers_model, speakers_qty,
            generator_model, generator_pwr,
            projector_model,
            microphones_model, microphones_qty,
            instruments_name, instruments_qty,
            mixer_image, speakers_image_str, generator_image, microphones_image_str, instruments_image_str
        ))
        conn.commit()
        conn.close()
        
        # Sync users to other databases
        sync_all_dbs()

        # Auto-login after successful registration
        session.clear()
        session['user_id'] = user_id
        session['username'] = username
        
        return jsonify({'success': True, 'message': 'DJ account created successfully', 'user_id': user_id, 'redirect': '/profile'})
    
    return render_template('account/djs.html', equipment_prices=DJ_EQUIPMENT_PRICES)


@account_bp.route('/account/venue', methods=['GET', 'POST'])
@require_webauthn_registration
def venue():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        location = request.form.get('location', '').strip()
        national_id = request.form.get('national_id', '').strip()
        daily_rate = parse_registration_rate(request.form.get('daily_rate'))
        if daily_rate is None:
            return jsonify({'success': False, 'message': 'Enter a valid daily rate greater than zero.'}), 400
        
        # Normalize phone number to +2547xxxxxxxx format
        normalized_phone, phone_msg = normalize_phone(phone)
        if normalized_phone is None:
            return jsonify({'success': False, 'message': phone_msg}), 400
        phone = normalized_phone
        
        if db.username_exists(username):
            return jsonify({'success': False, 'message': 'Username already exists'}), 400
        if db.email_exists(email):
            return jsonify({'success': False, 'message': 'Email already registered'}), 400

        profile_images = save_registration_uploads('profile_picture')
        profile_image = profile_images[0] if profile_images else None
        
        user_id = db.register_user(
            username, email, password, 'venue', phone, location, profile_image, title='Venue Owner',
            webauthn_ticket=request.environ.get('curyent.webauthn_ticket'), registration_path=request.path,
            device_hash=request.environ.get('curyent.registration_device_hash'),
        )
        
        if user_id is None:
            return jsonify({'success': False, 'message': 'Failed to register user'}), 500
        
        # Collect amenities
        amenities = []
        for key in request.form:
            if key.startswith('amenity_'):
                amenities.append(request.form[key])
        amenities_str = ','.join(amenities) if amenities else ''
        
        conn = db.get_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO event_venues (user_id, venue_name, venue_type, capacity, amenities, event_description, daily_rate, national_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, request.form.get('venue_name', ''), request.form.get('venue_type', ''),
              int(request.form.get('capacity', 0)), amenities_str,
              request.form.get('event_description', ''), daily_rate, national_id))
        conn.commit()
        conn.close()

        # Sync users to other databases
        sync_all_dbs()
        save_registration_photo_posts(user_id, 'venue_photos', 'Venue photo')

        # Auto-login after successful registration
        session.clear()
        session['user_id'] = user_id
        session['username'] = username
        
        return jsonify({'success': True, 'message': 'Venue account created successfully', 'user_id': user_id, 'redirect': '/profile'})
    
    return render_template('account/venue.html')


@account_bp.route('/account/photographer', methods=['GET', 'POST'])
@require_webauthn_registration
def photographer():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        location = request.form.get('location', '').strip()
        national_id = request.form.get('national_id', '').strip()
        daily_rate = parse_registration_rate(request.form.get('daily_rate'))
        if daily_rate is None:
            return jsonify({'success': False, 'message': 'Enter a valid daily rate greater than zero.'}), 400
        
        # Normalize phone number to +2547xxxxxxxx format
        normalized_phone, phone_msg = normalize_phone(phone)
        if normalized_phone is None:
            return jsonify({'success': False, 'message': phone_msg}), 400
        phone = normalized_phone
        
        if db.username_exists(username):
            return jsonify({'success': False, 'message': 'Username already exists'}), 400
        if db.email_exists(email):
            return jsonify({'success': False, 'message': 'Email already registered'}), 400

        profile_images = save_registration_uploads('profile_picture')
        profile_image = profile_images[0] if profile_images else None
        
        user_id = db.register_user(
            username, email, password, 'photographer', phone, location, profile_image, title='Photographer',
            webauthn_ticket=request.environ.get('curyent.webauthn_ticket'), registration_path=request.path,
            device_hash=request.environ.get('curyent.registration_device_hash'),
        )
        
        if user_id is None:
            return jsonify({'success': False, 'message': 'Failed to register user'}), 500
        
        # Collect services
        services = []
        for key in request.form:
            if key.startswith('service_'):
                services.append(request.form[key])
        services_str = ','.join(services) if services else ''
        
        conn = db.get_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO photographer_profiles (user_id, business_name, specialization, experience, camera_equipment, services, photographer_description, daily_rate, national_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, request.form.get('business_name', ''), request.form.get('specialization', ''),
              int(request.form.get('experience', 0)), request.form.get('camera_equipment', ''),
              services_str, request.form.get('photographer_description', ''), daily_rate, national_id))
        conn.commit()
        conn.close()

        # Sync users to other databases
        sync_all_dbs()
        save_registration_photo_posts(user_id, 'portfolio_photos', 'Photography portfolio')

        # Auto-login after successful registration
        session.clear()
        session['user_id'] = user_id
        session['username'] = username
        
        return jsonify({'success': True, 'message': 'Photographer account created successfully', 'user_id': user_id, 'redirect': '/profile'})
    
    return render_template('account/photographer.html')


@account_bp.route('/account/tents', methods=['GET', 'POST'])
@require_webauthn_registration
def tents():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        location = request.form.get('location', '').strip()
        national_id = request.form.get('national_id', '').strip()
        tent_amount = parse_registration_rate(request.form.get('tent_amount'))
        if tent_amount is None:
            return jsonify({'success': False, 'message': 'Enter a valid tent amount greater than zero.'}), 400
        try:
            total_tents = int(request.form.get('total_tents', '').strip())
        except (TypeError, ValueError):
            total_tents = 0
        if total_tents < 1:
            return jsonify({'success': False, 'message': 'Enter at least one available tent.'}), 400
        
        # Normalize phone number to +2547xxxxxxxx format
        normalized_phone, phone_msg = normalize_phone(phone)
        if normalized_phone is None:
            return jsonify({'success': False, 'message': phone_msg}), 400
        phone = normalized_phone
        
        if db.username_exists(username):
            return jsonify({'success': False, 'message': 'Username already exists'}), 400
        if db.email_exists(email):
            return jsonify({'success': False, 'message': 'Email already registered'}), 400

        profile_images = save_registration_uploads('profile_picture')
        profile_image = profile_images[0] if profile_images else None
        
        user_id = db.register_user(
            username, email, password, 'tent', phone, location, profile_image, title='Tent Rental',
            webauthn_ticket=request.environ.get('curyent.webauthn_ticket'), registration_path=request.path,
            device_hash=request.environ.get('curyent.registration_device_hash'),
        )
        
        if user_id is None:
            return jsonify({'success': False, 'message': 'Failed to register user'}), 500
        
        # Collect tent types
        tent_types = []
        for key in request.form:
            if key.startswith('tent_type_'):
                tent_types.append(request.form[key])
        tent_types_str = ','.join(tent_types) if tent_types else ''
        
        # Collect additional equipment
        equipment = []
        for key in request.form:
            if key.startswith('equipment_'):
                equipment.append(request.form[key])
        equipment_str = ','.join(equipment) if equipment else ''
        
        conn = db.get_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO tent_inventory (user_id, business_name, tent_types, tent_sizes, total_tents, additional_equipment, delivery, delivery_areas, tent_description, daily_rate, national_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, request.form.get('business_name', ''), tent_types_str,
              request.form.get('tent_sizes', ''), total_tents,
              equipment_str, request.form.get('delivery', ''), request.form.get('delivery_areas', ''),
              request.form.get('tent_description', ''), tent_amount, national_id))
        conn.commit()
        conn.close()

        # Sync users to other databases
        sync_all_dbs()
        save_registration_photo_posts(user_id, 'tent_photos', 'Tent photo')

        # Auto-login after successful registration
        session.clear()
        session['user_id'] = user_id
        session['username'] = username
        
        return jsonify({'success': True, 'message': 'Tent account created successfully', 'user_id': user_id, 'redirect': '/profile'})
    
    return render_template('account/tents.html')


@account_bp.route('/account/caterer', methods=['GET', 'POST'])
@require_webauthn_registration
def caterer():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        phone = request.form.get('phone', '').strip()
        location = request.form.get('location', '').strip()
        national_id = request.form.get('national_id', '').strip()
        daily_rate = parse_registration_rate(request.form.get('daily_rate'))
        if daily_rate is None:
            return jsonify({'success': False, 'message': 'Enter a valid daily rate greater than zero.'}), 400

        try:
            max_guests = int(request.form.get('max_guests', '').strip())
            min_guests_value = request.form.get('min_guests', '').strip()
            min_guests = int(min_guests_value) if min_guests_value else 0
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': 'Enter valid guest capacity numbers.'}), 400

        if max_guests <= 0 or min_guests < 0 or min_guests > max_guests:
            return jsonify({'success': False, 'message': 'Guest capacity must be positive and minimum guests cannot exceed maximum guests.'}), 400
        
        # Normalize phone number to +2547xxxxxxxx format
        normalized_phone, phone_msg = normalize_phone(phone)
        if normalized_phone is None:
            return jsonify({'success': False, 'message': phone_msg}), 400
        phone = normalized_phone
        
        if db.username_exists(username):
            return jsonify({'success': False, 'message': 'Username already exists'}), 400
        if db.email_exists(email):
            return jsonify({'success': False, 'message': 'Email already registered'}), 400

        profile_images = save_registration_uploads('profile_picture')
        profile_image = profile_images[0] if profile_images else None
        
        user_id = db.register_user(
            username, email, password, 'caterer', phone, location, profile_image, title='Caterer',
            webauthn_ticket=request.environ.get('curyent.webauthn_ticket'), registration_path=request.path,
            device_hash=request.environ.get('curyent.registration_device_hash'),
        )
        
        if user_id is None:
            return jsonify({'success': False, 'message': 'Failed to register user'}), 500
        
        # Collect services
        services = []
        for key in request.form:
            if key.startswith('service_'):
                services.append(request.form[key])
        services_str = ','.join(services) if services else ''
        
        # Collect dietary options
        dietary = []
        for key in request.form:
            if key.startswith('dietary_'):
                dietary.append(request.form[key])
        dietary_str = ','.join(dietary) if dietary else ''
        
        conn = db.get_db()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO caterer_profiles (user_id, business_name, cuisine_type, max_guests, min_guests, menu_items, services, dietary_options, caterer_description, daily_rate, national_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, request.form.get('business_name', ''), request.form.get('cuisine_type', ''),
              max_guests, min_guests, request.form.get('menu_items', ''),
              services_str, dietary_str, request.form.get('caterer_description', ''),
              daily_rate, national_id))
        conn.commit()
        conn.close()

        # Sync users to other databases
        sync_all_dbs()
        save_registration_photo_posts(user_id, 'food_photos', 'Food photo')

        # Auto-login after successful registration
        session.clear()
        session['user_id'] = user_id
        session['username'] = username
        
        return jsonify({'success': True, 'message': 'Caterer account created successfully', 'user_id': user_id, 'redirect': '/profile'})
    
    return render_template('account/caterer.html')


@account_bp.route('/account/logi', methods=['GET', 'POST'])
def logi():
    if request.method == 'POST':
        identifier = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        
        # Check if identifier (email or username) exists in database
        user_exists_by_email = db.email_exists(identifier)
        user_exists_by_username = db.username_exists(identifier)
        
        if not user_exists_by_email and not user_exists_by_username:
            # Identifier not found, redirect to role selection page for registration
            return redirect(url_for('account.about'))
        
        # Authenticate user (checks both email and username)
        user = db.login_user(identifier, password)
        if user:
            # Sync users to other databases
            sync_all_dbs()

            # Set session and redirect to home page
            session.clear()
            session['user_id'] = user['id']
            session['username'] = user['username']
            return redirect(url_for('home'))
        else:
            # Identifier exists but password is wrong
            return render_template('account/logi.html', error='Invalid password')
    
    return render_template('account/logi.html')


@account_bp.route('/api/device-account-status', methods=['GET'])
def device_account_status():
    status = db.get_device_account_status(request.environ.get('curyent.device_hash'))
    return jsonify({'success': True, **status})


@account_bp.route('/api/device-subscription/start', methods=['POST'])
def start_device_subscription():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Enter the phone number for the M-Pesa prompt.'}), 400

    status = db.get_device_account_status(request.environ.get('curyent.device_hash'))
    if status['can_create_account']:
        return jsonify({'success': True, 'already_allowed': True})

    from templates.book import mpesa as mpesa_module

    if not mpesa_module.is_configured() or mpesa_module.MPESA_ENVIRONMENT.lower() != 'production':
        return jsonify({
            'success': False,
            'message': 'Monthly account passes are temporarily unavailable. Live M-Pesa production payments must be configured first.',
        }), 503

    phone, phone_message = normalize_phone(str(data.get('phone', '')).strip())
    if phone is None:
        return jsonify({'success': False, 'message': phone_message}), 400

    device_hash = request.environ.get('curyent.device_hash')
    payment = db.create_device_subscription_payment(device_hash, phone)
    if not payment['eligible']:
        return jsonify({'success': True, 'already_allowed': True})
    if payment['existing']:
        return jsonify({
            'success': True,
            'payment_id': payment['payment_id'],
            'pending': True,
            'message': 'A payment request is already being processed. Check your phone and wait for confirmation.',
        })

    result = mpesa_module.initiate_stk_push(
        phone,
        db.DEVICE_SUBSCRIPTION_AMOUNT,
        account_reference='CURYENTPASS',
        transaction_desc='CURYENT 30-day account pass',
        callback_url=url_for('account.device_subscription_callback', _external=True, _scheme='https'),
    )
    if (not result.get('success') or result.get('simulated') or
            not result.get('checkout_request_id') or not result.get('merchant_request_id')):
        db.set_device_subscription_request(payment['payment_id'], None, None, False)
        return jsonify({
            'success': False,
            'message': result.get('message', 'Could not start the M-Pesa payment. No pass was activated.'),
        }), 502

    if not db.set_device_subscription_request(
            payment['payment_id'], result['checkout_request_id'], result['merchant_request_id'], True):
        return jsonify({
            'success': False,
            'message': 'The payment request could not be recorded. Check your M-Pesa messages before retrying.',
        }), 500

    return jsonify({
        'success': True,
        'payment_id': payment['payment_id'],
        'pending': True,
        'message': 'M-Pesa accepted the prompt. Enter your PIN on your phone to complete payment.',
    })


@account_bp.route('/api/device-subscription/status/<payment_id>', methods=['GET'])
def device_subscription_payment_status(payment_id):
    payment = db.get_device_subscription_payment(
        payment_id, request.environ.get('curyent.device_hash')
    )
    if not payment:
        return jsonify({'success': False, 'message': 'Payment request not found.'}), 404
    return jsonify({'success': True, **payment})


@account_bp.route('/api/mpesa/device-subscription/callback', methods=['POST'])
def device_subscription_callback():
    """Activate a browser-profile pass only after a correlated successful STK callback."""
    from templates.book import mpesa as mpesa_module

    callback = mpesa_module.handle_stk_callback(request.get_json(silent=True))
    if not callback.get('valid'):
        return jsonify({'message': callback.get('message', 'Invalid STK callback')}), 400

    callback_amount = None
    if callback.get('success'):
        try:
            decimal_amount = Decimal(str(callback.get('amount')))
            if decimal_amount.is_finite() and decimal_amount == decimal_amount.to_integral_value():
                callback_amount = int(decimal_amount)
        except (InvalidOperation, TypeError, ValueError, OverflowError):
            pass

    result = db.apply_device_subscription_callback(
        callback['checkout_request_id'],
        callback['merchant_request_id'],
        callback['success'],
        amount=callback_amount,
        receipt_number=callback.get('receipt_number'),
    )
    if result.get('status') == 'amount_mismatch':
        print('[M-Pesa Device Pass] Successful callback did not match the expected amount or receipt.')
    elif result.get('status') == 'unknown':
        print('[M-Pesa Device Pass] Received callback for an unknown payment request.')
    return jsonify({'message': 'Callback received'}), 200


@account_bp.route('/api/webauthn/register/options', methods=['POST'])
def webauthn_registration_options():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid passkey registration request.'}), 400
    username = str(data.get('username', '')).strip()
    email = str(data.get('email', '')).strip()
    registration_path = data.get('registration_path', '')

    if (not isinstance(registration_path, str) or registration_path not in REGISTRATION_PATHS or
            not username or len(username) > 100 or
            not email or len(email) > 254):
        return jsonify({'success': False, 'message': 'Enter a valid username and email address.'}), 400
    if db.username_exists(username):
        return jsonify({'success': False, 'message': 'Username already exists.'}), 409
    if db.email_exists(email):
        return jsonify({'success': False, 'message': 'Email already registered.'}), 409

    try:
        from webauthn import generate_registration_options, options_to_json
        from webauthn.helpers.structs import (
            AuthenticatorSelectionCriteria,
            ResidentKeyRequirement,
            UserVerificationRequirement,
        )

        rp_id, _ = webauthn_settings()
        user_handle = secrets.token_bytes(32)
        options = generate_registration_options(
            rp_id=rp_id,
            rp_name='CURYENT',
            user_id=user_handle,
            user_name=email,
            user_display_name=username,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
        )
        ticket = secrets.token_urlsafe(32)
        db.save_webauthn_registration_challenge(
            ticket, options.challenge, user_handle, username, email,
            registration_path, time.time() + 300,
        )
        return jsonify({
            'success': True,
            'ticket': ticket,
            'publicKey': json.loads(options_to_json(options)),
        })
    except ImportError:
        return jsonify({'success': False, 'message': 'Passkey support is not installed on the server.'}), 503
    except Exception:
        return jsonify({'success': False, 'message': 'Could not start passkey registration. Please try again.'}), 500


@account_bp.route('/api/webauthn/register/verify', methods=['POST'])
def webauthn_registration_verify():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid passkey response.'}), 400
    ticket = str(data.get('ticket', ''))
    credential = data.get('credential')
    pending = db.get_webauthn_registration_challenge(ticket)
    if (not pending or pending['verified'] or pending['expires_at'] <= time.time() or
            not isinstance(credential, dict)):
        return jsonify({'success': False, 'message': 'Passkey request expired. Please try again.'}), 400

    try:
        from webauthn import verify_registration_response

        rp_id, origin = webauthn_settings()
        verification = verify_registration_response(
            credential=credential,
            expected_challenge=pending['challenge'],
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
        response_data = credential.get('response', {})
        transports = response_data.get('transports', []) if isinstance(response_data, dict) else []
        if not isinstance(transports, list):
            transports = []
        transports = [value for value in transports if isinstance(value, str)]
        if not db.mark_webauthn_registration_verified(
                ticket, verification.credential_id, verification.credential_public_key,
                verification.sign_count, json.dumps(transports)):
            return jsonify({'success': False, 'message': 'Passkey request expired. Please start again.'}), 400
        return jsonify({'success': True, 'message': 'Passkey verified. Creating your account.'})
    except ImportError:
        return jsonify({'success': False, 'message': 'Passkey support is not installed on the server.'}), 503
    except Exception:
        return jsonify({'success': False, 'message': 'Passkey verification failed. Please try again.'}), 400


@account_bp.route('/api/webauthn/authentication/options', methods=['POST'])
def webauthn_authentication_options():
    try:
        from webauthn import generate_authentication_options, options_to_json
        from webauthn.helpers.structs import UserVerificationRequirement

        rp_id, _ = webauthn_settings()
        options = generate_authentication_options(
            rp_id=rp_id,
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        ticket = secrets.token_urlsafe(32)
        db.save_webauthn_authentication_challenge(ticket, options.challenge, time.time() + 300)
        return jsonify({
            'success': True,
            'ticket': ticket,
            'publicKey': json.loads(options_to_json(options)),
        })
    except ImportError:
        return jsonify({'success': False, 'message': 'Passkey support is not installed on the server.'}), 503
    except Exception:
        return jsonify({'success': False, 'message': 'Could not start passkey sign-in. Please try again.'}), 500


@account_bp.route('/api/webauthn/authentication/verify', methods=['POST'])
def webauthn_authentication_verify():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid passkey sign-in request.'}), 400
    ticket = str(data.get('ticket', ''))
    credential = data.get('credential')
    challenge = db.get_webauthn_authentication_challenge(ticket)
    if (not challenge or challenge['expires_at'] <= time.time() or
            not isinstance(credential, dict)):
        return jsonify({'success': False, 'message': 'Passkey sign-in request expired. Please try again.'}), 400

    try:
        from webauthn import base64url_to_bytes, verify_authentication_response

        credential_id = base64url_to_bytes(credential.get('rawId', ''))
        stored_credential = db.get_webauthn_credential(credential_id)
        response_data = credential.get('response', {})
        user_handle = response_data.get('userHandle') if isinstance(response_data, dict) else None
        if (not stored_credential or not user_handle or
                base64url_to_bytes(user_handle) != stored_credential['user_handle']):
            return jsonify({'success': False, 'message': 'Passkey sign-in failed. Check the passkey and try again.'}), 401

        rp_id, origin = webauthn_settings()
        verification = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge['challenge'],
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=stored_credential['credential_public_key'],
            credential_current_sign_count=stored_credential['sign_count'],
            require_user_verification=True,
        )
        if (verification.credential_id != credential_id or
                not db.complete_webauthn_authentication(
                    ticket, credential_id, verification.new_sign_count)):
            return jsonify({'success': False, 'message': 'Passkey sign-in failed. Please try again.'}), 401

        session.clear()
        session['user_id'] = stored_credential['user_id']
        session['username'] = stored_credential['username']
        return jsonify({'success': True, 'redirect': url_for('home')})
    except ImportError:
        return jsonify({'success': False, 'message': 'Passkey support is not installed on the server.'}), 503
    except Exception:
        return jsonify({'success': False, 'message': 'Passkey sign-in failed. Check the passkey and try again.'}), 401


@account_bp.route('/otp')
def otp():
    phone = request.args.get('phone', '')
    is_register = request.args.get('register', '0')
    is_forgot = request.args.get('forgot', '0')
    return render_template('account/otp.html', phone=phone, is_register=is_register, is_forgot=is_forgot)


# =========================
# API: Prepare OTP for Registration
# =========================

@account_bp.route('/api/prepare-otp', methods=['POST'])
def prepare_otp():
    """Reject the retired signup OTP flow; registrations now require passkeys."""
    return jsonify({'success': False, 'message': 'Signup now uses a passkey instead of SMS OTP.'}), 410


# =========================
# API: Complete Registration After OTP
# =========================

@account_bp.route('/api/complete-registration', methods=['POST'])
def complete_registration():
    """After OTP is verified, retrieve stored form data and complete registration."""
    return jsonify({'success': False, 'message': 'Signup now uses passkey verification.'}), 410

    # Kept temporarily for compatibility with older deployed browser pages.
    import json as json_mod

    # Check OTP verification
    if not session.get('otp_verified'):
        return jsonify({'success': False, 'message': 'Phone not verified'}), 400

    # Get stored form data from sessionStorage (sent as JSON)
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': 'No registration data'}), 400

    action = data.get('_action', '')
    phone = session.get('otp_phone', '')

    # Handle profile picture from form data (base64 or skip)
    profile_image = None
    # Note: profile pictures need to be handled separately via file upload
    # For now, registration without picture works

    # Determine role from action URL
    role = 'client'
    if '/djs' in action:
        role = 'dj'
    elif '/venue' in action:
        role = 'venue'
    elif '/photographer' in action:
        role = 'photographer'
    elif '/tents' in action:
        role = 'tent'
    elif '/caterer' in action:
        role = 'caterer'

    username = data.get('username', '').strip()
    email = data.get('email', '').strip()
    password = data.get('password', '')
    location = data.get('location', '').strip()

    # Check if username or email already exists
    if db.username_exists(username):
        return jsonify({'success': False, 'message': 'Username already exists'}), 400
    if db.email_exists(email):
        return jsonify({'success': False, 'message': 'Email already registered'}), 400

    # Title mapping
    title_map = {
        'dj': 'DJ',
        'venue': 'Venue Owner',
        'photographer': 'Photographer',
        'tent': 'Tent Rental',
        'caterer': 'Caterer',
        'client': None
    }

    # Register user
    user_id = db.register_user(username, email, password, role, phone, location, profile_image, title=title_map.get(role))

    if user_id is None:
        return jsonify({'success': False, 'message': 'Failed to register user'}), 500

    # Save role-specific data
    try:
        if role == 'dj':
            conn = db.get_db()
            cursor = conn.cursor()
            daily_rate = float(data.get('daily_rate', '0'))
            equipment_prices = {
                'equipment_pc': 700, 'equipment_controller': 800, 'equipment_mixer': 3000,
                'equipment_speakers': 3000, 'equipment_generator': 2000, 'equipment_projector': 2000,
                'equipment_microphones': 1500, 'equipment_instruments': 2000,
            }
            equipment_value = 0
            for equip_key, price in equipment_prices.items():
                if data.get(equip_key) == 'on':
                    equipment_value += price
            total_per_event = daily_rate + equipment_value
            national_id = data.get('national_id', '').strip()
            cursor.execute('''
                INSERT INTO dj_equipment (
                    user_id, total_per_event, national_id,
                    pc_model, controller_model, mixer_model,
                    speakers_model, speakers_quantity,
                    generator_model, generator_power,
                    projector_model,
                    microphones_model, microphones_quantity,
                    instruments_name, instruments_quantity
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                user_id, float(total_per_event), national_id,
                data.get('pc_model', ''), data.get('controller_model', ''), data.get('mixer_model', ''),
                data.get('speakers_model', ''), int(data.get('speakers_quantity', 0) or 0),
                data.get('generator_model', ''), float(data.get('generator_power', 0) or 0),
                data.get('projector_model', ''),
                data.get('microphones_model', ''), int(data.get('microphones_quantity', 0) or 0),
                data.get('instruments_name', ''), int(data.get('instruments_quantity', 0) or 0)
            ))
            conn.commit()
            conn.close()

        elif role == 'venue':
            conn = db.get_db()
            cursor = conn.cursor()
            amenities = [v for k, v in data.items() if k.startswith('amenity_') and v]
            amenities_str = ','.join(amenities)
            cursor.execute('''
                INSERT INTO event_venues (user_id, venue_name, venue_type, capacity, amenities, event_description, daily_rate, national_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, data.get('venue_name', ''), data.get('venue_type', ''),
                  int(data.get('capacity', 0) or 0), amenities_str,
                  data.get('event_description', ''), float(data.get('daily_rate', 0) or 0),
                  data.get('national_id', '')))
            conn.commit()
            conn.close()

        elif role == 'photographer':
            conn = db.get_db()
            cursor = conn.cursor()
            services = [v for k, v in data.items() if k.startswith('service_') and v]
            services_str = ','.join(services)
            cursor.execute('''
                INSERT INTO photographer_profiles (user_id, business_name, specialization, experience, camera_equipment, services, photographer_description, daily_rate, national_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, data.get('business_name', ''), data.get('specialization', ''),
                  int(data.get('experience', 0) or 0), data.get('camera_equipment', ''),
                  services_str, data.get('photographer_description', ''),
                  float(data.get('daily_rate', 0) or 0), data.get('national_id', '')))
            conn.commit()
            conn.close()

        elif role == 'tent':
            conn = db.get_db()
            cursor = conn.cursor()
            tent_types = [v for k, v in data.items() if k.startswith('tent_type_') and v]
            tent_types_str = ','.join(tent_types)
            equipment = [v for k, v in data.items() if k.startswith('equipment_') and v]
            equipment_str = ','.join(equipment)
            cursor.execute('''
                INSERT INTO tent_inventory (user_id, business_name, tent_types, tent_sizes, total_tents, additional_equipment, delivery, delivery_areas, tent_description, daily_rate, national_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, data.get('business_name', ''), tent_types_str,
                  data.get('tent_sizes', ''), int(data.get('total_tents', 0) or 0),
                  equipment_str, data.get('delivery', ''), data.get('delivery_areas', ''),
                  data.get('tent_description', ''), float(data.get('daily_rate', 0) or 0),
                  data.get('national_id', '')))
            conn.commit()
            conn.close()

        elif role == 'caterer':
            conn = db.get_db()
            cursor = conn.cursor()
            services = [v for k, v in data.items() if k.startswith('service_') and v]
            services_str = ','.join(services)
            dietary = [v for k, v in data.items() if k.startswith('dietary_') and v]
            dietary_str = ','.join(dietary)
            cursor.execute('''
                INSERT INTO caterer_profiles (user_id, business_name, cuisine_type, max_guests, min_guests, menu_items, services, dietary_options, caterer_description, daily_rate, national_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, data.get('business_name', ''), data.get('cuisine_type', ''),
                  int(data.get('max_guests', 0) or 0), int(data.get('min_guests', 0) or 0),
                  data.get('menu_items', ''),
                  services_str, dietary_str, data.get('caterer_description', ''),
                  float(data.get('daily_rate', 0) or 0), data.get('national_id', '')))
            conn.commit()
            conn.close()

    except Exception as e:
        print(f'[Registration Error] {str(e)}')
        return jsonify({'success': False, 'message': f'Failed to save {role} data'}), 500

    # Sync users to other databases
    sync_all_dbs()

    # Auto-login
    session['user_id'] = user_id
    session['username'] = username
    session['otp_verified'] = True

    # Determine redirect
    redirect_url = '/profile'
    if role == 'client':
        redirect_url = url_for('home')

    return jsonify({
        'success': True,
        'message': f'{role.title()} account created successfully',
        'user_id': user_id,
        'redirect': redirect_url
    })


@account_bp.route('/account')
def account_redirect():
    """Redirect /account to profile for logged-in users, or to login for guests."""
    from flask import redirect
    user_id = session.get('user_id')
    if user_id:
        return redirect('/profile')
    return redirect('/account/logi')


@account_bp.route('/role')
def about():
    return render_template('home/role.html')


# =========================
# API: Check Username Availability
# =========================

@account_bp.route('/api/check-username', methods=['POST'])
def check_username():
    data = request.get_json()
    username = data.get('username', '').strip()
    
    if not username:
        return jsonify({'available': False, 'message': 'Username is required'}), 400
    
    exists = db.username_exists(username)
    return jsonify({'available': not exists, 'message': 'Username already exists' if exists else 'Username is available'})


# =========================
# API: Check Email Availability
# =========================

@account_bp.route('/api/check-email', methods=['POST'])
def check_email():
    data = request.get_json()
    email = data.get('email', '').strip()
    
    if not email:
        return jsonify({'available': False, 'message': 'Email is required'}), 400
    
    exists = db.email_exists(email)
    if exists:
        return jsonify({'available': False, 'message': 'Email already registered', 'redirect': '/account/logi'})
    return jsonify({'available': True, 'message': 'Email is available'})


# =========================
# API: Forgot Password (Email-based)
# =========================

@account_bp.route('/api/forgot-password', methods=['POST'])
def forgot_password():
    """Handle forgot password flow: look up email, find phone, send OTP.
    If email doesn't exist, return a redirect to the role registration page."""
    session.pop('otp_verified', None)
    session.pop('otp_phone', None)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Email is required'}), 400
    email = data.get('email', '').strip().lower()

    if not email:
        return jsonify({'success': False, 'message': 'Email is required'}), 400

    # Look up user by email
    user = db.get_user_by_email(email)

    if user is None:
        # Email not found — direct to registration
        return jsonify({
            'success': False,
            'emailExists': False,
            'message': 'No account found with this email. Please create an account.',
            'redirect': '/role'
        }), 404

    # Check if user has a phone number
    phone = user['phone']
    if not phone:
        return jsonify({
            'success': False,
            'emailExists': True,
            'message': 'No phone number registered for this email. Please contact support.'
        }), 400

    # Generate and send OTP to the user's phone
    otp_code = whatsapp.generate_otp()
    db.save_otp_code(phone, otp_code)
    result = whatsapp.send_whatsapp_otp(phone, otp_code)

    if result['success']:
        return jsonify({
            'success': True,
            'emailExists': True,
            'message': 'OTP sent to your registered phone number',
            'phone': phone
        })
    else:
        # Allow the user to reach the recovery screen and retry SMS delivery.
        return jsonify({
            'success': True,
            'emailExists': True,
            'message': 'SMS delivery failed. Please try sending again from the next screen.',
            'phone': phone,
            'otpSent': False
        })


# =========================
# API: Send SMS OTP for password recovery
# =========================

@account_bp.route('/api/send-otp', methods=['POST'])
def send_otp():
    data = request.get_json()
    phone = data.get('phone', '').strip()

    if not phone:
        return jsonify({'success': False, 'message': 'Phone number is required'}), 400

    # Normalize the phone number before sending the recovery code.
    normalized, msg = normalize_phone(phone)
    if normalized is None:
        return jsonify({'success': False, 'message': msg}), 400
    phone = normalized

    session.pop('otp_verified', None)
    session.pop('otp_phone', None)

    # Generate OTP code
    otp_code = whatsapp.generate_otp()

    # Save to database
    db.save_otp_code(phone, otp_code)

    # Send via SMS.
    result = whatsapp.send_whatsapp_otp(phone, otp_code)

    if result['success']:
        return jsonify({
            'success': True,
            'message': result['message'],
            'phone': phone
        })
    return jsonify({
        'success': False,
        'message': 'SMS delivery failed. Check your number or try again later.',
        'phone': phone,
        'otpSent': False,
    }), 502


# =========================
# API: Verify OTP Code
# =========================

@account_bp.route('/api/verify-otp', methods=['POST'])
def verify_otp():
    data = request.get_json()
    phone = data.get('phone', '').strip()
    otp_code = data.get('otp_code', '').strip()

    if not phone or not otp_code:
        return jsonify({'success': False, 'message': 'Phone number and OTP code are required'}), 400

    # Normalize the phone number before checking the recovery code.
    normalized, msg = normalize_phone(phone)
    if normalized is None:
        return jsonify({'success': False, 'message': msg}), 400
    phone = normalized

    # Verify OTP
    if db.verify_otp(phone, otp_code):
        session['otp_verified'] = True
        session['otp_phone'] = phone
        return jsonify({'success': True, 'message': 'Phone number verified successfully'})
    else:
        return jsonify({'success': False, 'message': 'Invalid or expired OTP code'}), 400


# =========================
# API: Reset Password
# =========================

@account_bp.route('/api/reset-password', methods=['POST'])
def reset_password():
    """Reset user password after OTP verification via forgot password flow."""
    data = request.get_json()
    phone = data.get('phone', '').strip()
    new_password = data.get('new_password', '')
    confirm_password = data.get('confirm_password', '')

    if not phone or not new_password or not confirm_password:
        return jsonify({'success': False, 'message': 'All fields are required'}), 400

    # Validate password match
    if new_password != confirm_password:
        return jsonify({'success': False, 'message': 'Passwords do not match'}), 400

    # Validate password strength
    if len(new_password) < 6:
        return jsonify({'success': False, 'message': 'Password must be at least 6 characters'}), 400

    # Normalize phone number
    normalized, msg = normalize_phone(phone)
    if normalized is None:
        return jsonify({'success': False, 'message': msg}), 400
    phone = normalized

    # Check OTP verification
    if not session.get('otp_verified') or session.get('otp_phone') != phone:
        return jsonify({'success': False, 'message': 'Phone not verified'}), 400

    # Find user by phone number
    conn = db.get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id FROM users WHERE phone = ?', (phone,))
    user = cursor.fetchone()

    if not user:
        conn.close()
        return jsonify({'success': False, 'message': 'No account found with this phone number'}), 404

    # Hash and update password
    from werkzeug.security import generate_password_hash
    hashed_password = generate_password_hash(new_password)
    cursor.execute('UPDATE users SET password = ? WHERE id = ?', (hashed_password, user['id']))
    conn.commit()
    conn.close()
    session.pop('otp_verified', None)
    session.pop('otp_phone', None)

    return jsonify({
        'success': True,
        'message': 'Password reset successfully'
    })


