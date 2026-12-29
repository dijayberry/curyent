"""
Admin blueprint — management panel for CURYENT.
Provides database browsing, user management, booking management, and UI customization.
"""
import math
import os
import re
import sqlite3
from datetime import datetime, timezone
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from flask import Blueprint, current_app, render_template, jsonify, request, session, redirect, url_for, send_file
import templates.admin.admin_db as admin_db
import templates.account.db as main_db
import templates.book.book as book_module
import templates.profile.profile as profile_module
import templates.chat.chat as chat_module
import templates.notifications.noti as noti_module
import templates.social.social as social_module

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

GLOBAL_THEME_DEFAULTS = {
    'color_primary': '#6366f1',
    'color_secondary': '#8b5cf6',
    'color_background': '#0f172a',
    'color_surface': '#1e293b',
    'color_text': '#e2e8f0',
    'color_muted': '#94a3b8',
    'color_border': '#334155',
    'color_button_bg': '#6366f1',
    'color_button_text': '#ffffff',
}
GLOBAL_THEME_FONTS = {
    'system': "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Roboto', sans-serif",
    'serif': "Georgia, 'Times New Roman', serif",
    'rounded': "'Trebuchet MS', 'Segoe UI', sans-serif",
}


@admin_bp.after_app_request
def inject_site_theme_stylesheet(response):
    """Apply the admin-configured theme stylesheet to all rendered app pages."""
    if response.content_type and 'text/html' in response.content_type:
        try:
            html = response.get_data(as_text=True)
            theme_styles = (
                '<link rel="stylesheet" href="/static/css/site-theme.css">'
                '<link rel="stylesheet" href="/admin/api/public/theme.css">'
            )
            if '</head>' in html and '/static/css/site-theme.css' not in html:
                html = html.replace('</head>', theme_styles + '\n</head>', 1)
                response.set_data(html.encode('utf-8'))
        except Exception:
            current_app.logger.exception('Unable to inject the global theme stylesheet')
    return response


# =========================
# Authentication Helper
# =========================

def require_admin(f):
    """Decorator to require admin authentication."""
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_authenticated'):
            return redirect(url_for('admin.login'))
        return f(*args, **kwargs)
    return decorated_function


PROVIDER_PROFILE_FIELDS = {
    'dj': {
        'table': 'dj_equipment',
        'fields': {
            'pc_model': ('PC model', 'text'),
            'controller_model': ('Controller model', 'text'),
            'mixer_model': ('Mixer model', 'text'),
            'speakers_model': ('Speakers model', 'text'),
            'speakers_quantity': ('Speakers quantity', 'integer'),
            'generator_model': ('Generator model', 'text'),
            'generator_power': ('Generator power', 'number'),
            'projector_model': ('Projector model', 'text'),
            'microphones_model': ('Microphones model', 'text'),
            'microphones_quantity': ('Microphones quantity', 'integer'),
            'instruments_name': ('Instruments', 'text'),
            'instruments_quantity': ('Instruments quantity', 'integer'),
            'total_per_event': ('Amount per event (KES)', 'price'),
        },
        'price_field': 'total_per_event',
        'price_label': 'Per event',
    },
    'venue': {
        'table': 'event_venues',
        'fields': {
            'venue_name': ('Venue name', 'text'),
            'venue_type': ('Venue type', 'text'),
            'capacity': ('Capacity', 'integer'),
            'amenities': ('Amenities', 'text'),
            'event_description': ('Description', 'text'),
            'daily_rate': ('Amount paid daily (KES)', 'price'),
        },
        'price_field': 'daily_rate',
        'price_label': 'Daily amount',
    },
    'photographer': {
        'table': 'photographer_profiles',
        'fields': {
            'business_name': ('Business name', 'text'),
            'specialization': ('Specialization', 'text'),
            'experience': ('Years of experience', 'integer'),
            'camera_equipment': ('Camera equipment', 'text'),
            'services': ('Services', 'text'),
            'photographer_description': ('Description', 'text'),
            'daily_rate': ('Amount paid daily (KES)', 'price'),
        },
        'price_field': 'daily_rate',
        'price_label': 'Daily amount',
    },
    'tent': {
        'table': 'tent_inventory',
        'fields': {
            'business_name': ('Business name', 'text'),
            'tent_types': ('Tent types', 'text'),
            'tent_sizes': ('Tent sizes', 'text'),
            'total_tents': ('Total tents available', 'integer'),
            'additional_equipment': ('Additional equipment', 'text'),
            'delivery': ('Delivery offered', 'text'),
            'delivery_areas': ('Delivery areas', 'text'),
            'tent_description': ('Description', 'text'),
            'daily_rate': ('Amount per tent (KES)', 'price'),
        },
        'price_field': 'daily_rate',
        'price_label': 'Per tent amount',
    },
    'caterer': {
        'table': 'caterer_profiles',
        'fields': {
            'business_name': ('Business name', 'text'),
            'cuisine_type': ('Cuisine type', 'text'),
            'max_guests': ('Maximum guests', 'integer'),
            'min_guests': ('Minimum guests', 'integer'),
            'menu_items': ('Menu items', 'text'),
            'services': ('Services', 'text'),
            'dietary_options': ('Dietary options', 'text'),
            'caterer_description': ('Description', 'text'),
            'daily_rate': ('Amount paid daily (KES)', 'price'),
        },
        'price_field': 'daily_rate',
        'price_label': 'Daily amount',
    },
}

SENSITIVE_TABLE_COLUMNS = {
    'auth', 'endpoint', 'national_id', 'p256dh', 'user_handle', 'visitor_hash', 'device_hash',
}
SENSITIVE_TABLE_COLUMN_PARTS = (
    'password', 'secret', 'token', 'otp', 'credential', 'challenge', 'ticket',
    'private_key', 'api_key',
)


def get_visible_table_columns(cursor, table_name):
    """Return existing table columns excluding credentials and sensitive identifiers."""
    if not re.fullmatch(r'[A-Za-z0-9_]+', table_name or ''):
        return []
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (table_name,))
    if not cursor.fetchone():
        return []
    cursor.execute(f"PRAGMA table_info([{table_name}])")
    return [
        column['name'] for column in cursor.fetchall()
        if column['name'].lower() not in SENSITIVE_TABLE_COLUMNS and
        not any(part in column['name'].lower() for part in SENSITIVE_TABLE_COLUMN_PARTS)
    ]


# =========================
# Login / Logout
# =========================

@admin_bp.route('/login', methods=['GET', 'POST'])
def login():
    """Admin login page."""
    if session.get('admin_authenticated'):
        return redirect(url_for('admin.dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        if admin_db.verify_admin_credentials(username, password):
            session['admin_authenticated'] = True
            return redirect(url_for('admin.dashboard'))
        return render_template('admin/login.html', error='Incorrect username or password')

    return render_template('admin/login.html')


@admin_bp.route('/logout')
def logout():
    """Admin logout."""
    session.pop('admin_authenticated', None)
    return redirect(url_for('admin.login'))


# =========================
# Dashboard
# =========================

@admin_bp.route('/')
@require_admin
def dashboard():
    """Admin dashboard with statistics overview."""
    stats = get_dashboard_stats()
    return render_template('admin/dashboard.html', stats=stats)


@admin_bp.route('/analytics')
@require_admin
def analytics():
    """Show privacy-minimal visitor and successful-registration totals."""
    report = main_db.get_site_analytics(days=30)
    return render_template('admin/analytics.html', report=report)


def get_dashboard_stats():
    """Gather statistics from all databases."""
    stats = {}

    # Main DB stats
    try:
        conn = main_db.get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) as count FROM users')
        stats['total_users'] = cursor.fetchone()['count']

        cursor.execute('SELECT role, COUNT(*) as count FROM users GROUP BY role')
        stats['users_by_role'] = {row['role']: row['count'] for row in cursor.fetchall()}

        cursor.execute('SELECT COUNT(*) as count FROM dj_equipment')
        stats['total_djs_equipped'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM event_venues')
        stats['total_venues'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM photographer_profiles')
        stats['total_photographers'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM tent_inventory')
        stats['total_tents'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM caterer_profiles')
        stats['total_caterers'] = cursor.fetchone()['count']

        conn.close()
    except Exception:
        pass

    # Booking DB stats
    try:
        conn = book_module.get_book_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) as count FROM bookings')
        stats['total_bookings'] = cursor.fetchone()['count']

        cursor.execute("SELECT COUNT(*) as count FROM bookings WHERE status = 'pending'")
        stats['pending_bookings'] = cursor.fetchone()['count']

        cursor.execute("SELECT COUNT(*) as count FROM bookings WHERE status = 'accepted'")
        stats['accepted_bookings'] = cursor.fetchone()['count']

        cursor.execute("SELECT COUNT(*) as count FROM bookings WHERE status = 'declined'")
        stats['declined_bookings'] = cursor.fetchone()['count']

        cursor.execute("SELECT COUNT(*) as count FROM bookings WHERE payout_status = 'paid'")
        stats['paid_bookings'] = cursor.fetchone()['count']

        conn.close()
    except Exception:
        pass

    # Chat DB stats
    try:
        conn = chat_module.get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) as count FROM conversations')
        stats['total_conversations'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM messages')
        stats['total_messages'] = cursor.fetchone()['count']

        conn.close()
    except Exception:
        pass

    # Notification DB stats
    try:
        conn = noti_module.get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) as count FROM notifications')
        stats['total_notifications'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM notifications WHERE is_read = 0')
        stats['unread_notifications'] = cursor.fetchone()['count']

        conn.close()
    except Exception:
        pass

    # Probase DB stats
    try:
        conn = profile_module.get_probase_db()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) as count FROM feedback')
        stats['total_feedback'] = cursor.fetchone()['count']

        cursor.execute('SELECT COUNT(*) as count FROM posts')
        stats['total_posts'] = cursor.fetchone()['count']

        conn.close()
    except Exception:
        pass

    return stats


# =========================
# Database Browser
# =========================

@admin_bp.route('/databases')
@require_admin
def databases():
    """List all databases and their tables."""
    db_info = get_all_db_info()
    return render_template('admin/databases.html', db_info=db_info)


def get_all_db_info():
    """Get information about all databases and their tables."""
    dbs = [
        ('curyent.db', main_db.get_db, main_db.DB_PATH),
        ('booking.db', book_module.get_book_db, book_module.BOOK_DB_PATH),
        ('probase.db', profile_module.get_probase_db, profile_module.PROBASE_DB_PATH),
        ('chatbase.db', chat_module.get_db, chat_module.CHAT_DB_PATH),
        ('notibase.db', noti_module.get_db, noti_module.NOTI_DB_PATH),
        ('admin.db', admin_db.get_db, admin_db.ADMIN_DB_PATH),
        ('social.db', social_module.get_social_db, social_module.SOCIAL_DB_PATH),
    ]

    db_info = []
    for name, get_conn_func, path in dbs:
        try:
            conn = get_conn_func()
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            tables = []
            for row in cursor.fetchall():
                table_name = row['name']
                cursor.execute(f"SELECT COUNT(*) as count FROM [{table_name}]")
                count = cursor.fetchone()['count']
                cursor.execute(f"PRAGMA table_info([{table_name}])")
                columns = [col['name'] for col in cursor.fetchall()]
                tables.append({
                    'name': table_name,
                    'row_count': count,
                    'columns': columns
                })
            conn.close()
            db_info.append({
                'name': name,
                'path': path,
                'tables': tables
            })
        except Exception as e:
            db_info.append({
                'name': name,
                'path': path,
                'tables': [],
                'error': str(e)
            })

    return db_info


@admin_bp.route('/table/<db_name>/<table_name>')
@require_admin
def browse_table(db_name, table_name):
    """Browse a specific table's data."""
    limit = min(max(request.args.get('limit', 100, type=int), 1), 500)
    offset = max(request.args.get('offset', 0, type=int), 0)
    search = request.args.get('search', '')

    db_map = {
        'curyent.db': main_db.get_db,
        'booking.db': book_module.get_book_db,
        'probase.db': profile_module.get_probase_db,
        'chatbase.db': chat_module.get_db,
        'notibase.db': noti_module.get_db,
        'admin.db': admin_db.get_db,
        'social.db': social_module.get_social_db,
    }

    get_conn_func = db_map.get(db_name)
    if not get_conn_func:
        return jsonify({'error': 'Database not found'}), 404

    try:
        conn = get_conn_func()
        cursor = conn.cursor()

        # Get columns
        columns = get_visible_table_columns(cursor, table_name)
        if not columns:
            conn.close()
            return jsonify({'error': 'Table not found or contains no administrator-visible columns'}), 404
        selected_columns = ', '.join(f'[{column}]' for column in columns)

        # Get data
        if search:
            # Build search query across all text columns
            conditions = []
            params = []
            for col in columns:
                conditions.append(f"[{col}] LIKE ?")
                params.append(f'%{search}%')
            where_clause = f"WHERE ({' OR '.join(conditions)})"
            cursor.execute(f"SELECT {selected_columns} FROM [{table_name}] {where_clause} LIMIT ? OFFSET ?", params + [limit, offset])
        else:
            cursor.execute(f"SELECT {selected_columns} FROM [{table_name}] LIMIT ? OFFSET ?", (limit, offset))

        rows = []
        for row in cursor.fetchall():
            rows.append(dict(row))

        # Get total count
        if search:
            count_params = params.copy()
            cursor.execute(f"SELECT COUNT(*) as count FROM [{table_name}] {where_clause}", count_params)
        else:
            cursor.execute(f"SELECT COUNT(*) as count FROM [{table_name}]")
        total = cursor.fetchone()['count']

        conn.close()
        page_end = min(offset + limit, total)

        return render_template(
            'admin/browse_table.html',
            db_name=db_name,
            table_name=table_name,
            columns=columns,
            rows=rows,
            total=total,
            limit=limit,
            offset=offset,
            page_end=page_end,
            search=search
        )
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/table/<db_name>/<table_name>', methods=['GET'])
@require_admin
def api_browse_table(db_name, table_name):
    """API endpoint for browsing table data (JSON)."""
    limit = min(max(request.args.get('limit', 100, type=int), 1), 500)
    offset = max(request.args.get('offset', 0, type=int), 0)
    search = request.args.get('search', '')

    db_map = {
        'curyent.db': main_db.get_db,
        'booking.db': book_module.get_book_db,
        'probase.db': profile_module.get_probase_db,
        'chatbase.db': chat_module.get_db,
        'notibase.db': noti_module.get_db,
        'admin.db': admin_db.get_db,
        'social.db': social_module.get_social_db,
    }

    get_conn_func = db_map.get(db_name)
    if not get_conn_func:
        return jsonify({'error': 'Database not found'}), 404

    try:
        conn = get_conn_func()
        cursor = conn.cursor()

        columns = get_visible_table_columns(cursor, table_name)
        if not columns:
            conn.close()
            return jsonify({'error': 'Table not found or contains no administrator-visible columns'}), 404
        selected_columns = ', '.join(f'[{column}]' for column in columns)

        if search:
            conditions = []
            params = []
            for col in columns:
                conditions.append(f"[{col}] LIKE ?")
                params.append(f'%{search}%')
            where_clause = f"WHERE ({' OR '.join(conditions)})"
            cursor.execute(f"SELECT {selected_columns} FROM [{table_name}] {where_clause} LIMIT ? OFFSET ?", params + [limit, offset])
        else:
            cursor.execute(f"SELECT {selected_columns} FROM [{table_name}] LIMIT ? OFFSET ?", (limit, offset))

        rows = [dict(row) for row in cursor.fetchall()]

        if search:
            cursor.execute(f"SELECT COUNT(*) as count FROM [{table_name}] {where_clause}", params)
        else:
            cursor.execute(f"SELECT COUNT(*) as count FROM [{table_name}]")
        total = cursor.fetchone()['count']

        conn.close()
        return jsonify({
            'columns': columns,
            'rows': rows,
            'total': total,
            'limit': limit,
            'offset': offset
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# =========================
# User Management
# =========================

@admin_bp.route('/users')
@require_admin
def users():
    """List all users."""
    search = request.args.get('search', '')
    role = request.args.get('role', '')

    conn = main_db.get_db()
    cursor = conn.cursor()

    query = '''
        SELECT id, username, email, role, title, phone, location, profile_image, created_at, is_active
        FROM users WHERE 1=1
    '''
    params = []

    if search:
        query += " AND (username LIKE ? OR email LIKE ? OR location LIKE ?)"
        params.extend([f'%{search}%', f'%{search}%', f'%{search}%'])

    if role:
        query += " AND role = ?"
        params.append(role)

    query += " ORDER BY created_at DESC"
    cursor.execute(query, params)
    users_list = [dict(row) for row in cursor.fetchall()]

    # Get roles for filter
    cursor.execute("SELECT DISTINCT role FROM users ORDER BY role")
    roles = [row['role'] for row in cursor.fetchall()]

    conn.close()

    return render_template(
        'admin/users.html',
        users=users_list,
        roles=roles,
        search=search,
        role=role
    )


@admin_bp.route('/api/users/<int:user_id>', methods=['GET'])
@require_admin
def get_user(user_id):
    """Get user details."""
    conn = main_db.get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, username, email, role, title, phone, location, profile_image, created_at, is_active
        FROM users WHERE id = ?
    ''', (user_id,))
    user = cursor.fetchone()
    conn.close()

    if user:
        return jsonify(dict(user))
    return jsonify({'error': 'User not found'}), 404


@admin_bp.route('/api/users/<int:user_id>', methods=['PUT'])
@require_admin
def update_user(user_id):
    """Update a user."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid user update'}), 400
    conn = main_db.get_db()
    cursor = conn.cursor()

    updates = []
    values = []
    for field in ['username', 'email', 'role', 'title', 'phone', 'location', 'profile_image']:
        if field in data:
            updates.append(f"{field} = ?")
            values.append(data[field])

    if 'password' in data and data['password']:
        from werkzeug.security import generate_password_hash
        updates.append("password = ?")
        values.append(generate_password_hash(data['password']))

    if 'is_active' in data:
        active_value = data['is_active']
        if type(active_value) not in (bool, int) or active_value not in (0, 1):
            conn.close()
            return jsonify({'success': False, 'message': 'Account status must be active or suspended'}), 400
        updates.append('is_active = ?')
        values.append(int(active_value))

    if updates:
        values.append(user_id)
        cursor.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", values)
        if cursor.rowcount == 0:
            conn.close()
            return jsonify({'success': False, 'message': 'User not found'}), 404
        conn.commit()

    conn.close()
    return jsonify({'success': True})


@admin_bp.route('/api/users/<int:user_id>', methods=['DELETE'])
@require_admin
def delete_user(user_id):
    """Delete a user and all related data."""
    # Delete from all databases
    try:
        conn = main_db.get_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM device_account_links WHERE user_id = ?', (user_id,))
        cursor.execute('DELETE FROM users WHERE id = ?', (user_id,))
        conn.commit()
        conn.close()
    except Exception:
        pass

    try:
        conn = book_module.get_book_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM bookings WHERE booker_id = ? OR booked_id = ?', (user_id, user_id))
        cursor.execute('DELETE FROM users WHERE id = ?', (user_id,))
        conn.commit()
        conn.close()
    except Exception:
        pass

    try:
        conn = profile_module.get_probase_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM feedback WHERE user_id = ? OR from_user_id = ?', (user_id, user_id))
        cursor.execute('DELETE FROM posts WHERE user_id = ?', (user_id,))
        cursor.execute('DELETE FROM users WHERE id = ?', (user_id,))
        conn.commit()
        conn.close()
    except Exception:
        pass

    try:
        conn = noti_module.get_db()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM notifications WHERE user_id = ?', (user_id,))
        conn.commit()
        conn.close()
    except Exception:
        pass

    return jsonify({'success': True})


# =========================
# Provider Profile Management
# =========================

@admin_bp.route('/providers')
@require_admin
def providers():
    """List provider accounts and their public business profile summaries."""
    search = request.args.get('search', '').strip().lower()
    role_filter = request.args.get('role', '')
    conn = main_db.get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, username, email, role, location
        FROM users
        WHERE role IN ('dj', 'venue', 'photographer', 'tent', 'caterer')
        ORDER BY username COLLATE NOCASE
    ''')
    account_rows = [dict(row) for row in cursor.fetchall()]

    providers_by_id = {}
    for role, spec in PROVIDER_PROFILE_FIELDS.items():
        role_users = [row for row in account_rows if row['role'] == role]
        if not role_users:
            continue
        profile_columns = list(spec['fields'])
        quoted_columns = ', '.join(f'[{column}]' for column in profile_columns)
        try:
            cursor.execute(f"SELECT user_id, {quoted_columns} FROM [{spec['table']}]")
            role_profiles = {row['user_id']: dict(row) for row in cursor.fetchall()}
        except sqlite3.OperationalError:
            role_profiles = {}

        for account in role_users:
            profile = role_profiles.get(account['id'], {})
            providers_by_id[account['id']] = {
                **account,
                'profile_name': profile.get('business_name') or profile.get('venue_name') or account['username'],
                'price': profile.get(spec['price_field']),
                'price_label': spec['price_label'],
                'has_profile': bool(profile),
            }
    conn.close()

    provider_list = list(providers_by_id.values())
    if role_filter in PROVIDER_PROFILE_FIELDS:
        provider_list = [provider for provider in provider_list if provider['role'] == role_filter]
    if search:
        provider_list = [provider for provider in provider_list if search in ' '.join(
            str(provider.get(field) or '') for field in ('username', 'email', 'location', 'profile_name', 'role')
        ).lower()]

    return render_template('admin/providers.html', providers=provider_list, role=role_filter, search=search)


@admin_bp.route('/api/providers/<int:user_id>', methods=['GET'])
@require_admin
def get_provider(user_id):
    """Return editable provider fields without identity numbers or credential data."""
    conn = main_db.get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id, username, role FROM users WHERE id = ?', (user_id,))
    user = cursor.fetchone()
    if not user or user['role'] not in PROVIDER_PROFILE_FIELDS:
        conn.close()
        return jsonify({'error': 'Provider not found'}), 404

    spec = PROVIDER_PROFILE_FIELDS[user['role']]
    try:
        cursor.execute(f"SELECT * FROM [{spec['table']}] WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
    except sqlite3.OperationalError:
        row = None
    conn.close()
    if not row:
        return jsonify({'error': 'Provider profile not found'}), 404

    row_data = dict(row)
    fields = [
        {'key': key, 'label': label, 'kind': kind, 'value': row_data.get(key)}
        for key, (label, kind) in spec['fields'].items()
        if key in row_data
    ]
    return jsonify({'id': user['id'], 'username': user['username'], 'role': user['role'], 'fields': fields})


@admin_bp.route('/api/providers/<int:user_id>', methods=['PUT'])
@require_admin
def update_provider(user_id):
    """Update only whitelisted provider profile fields with type and price validation."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid profile update'}), 400
    profile_updates = data.get('profile')
    if not isinstance(profile_updates, dict) or not profile_updates:
        return jsonify({'success': False, 'message': 'Choose at least one profile field to update'}), 400

    conn = main_db.get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT role FROM users WHERE id = ?', (user_id,))
    user = cursor.fetchone()
    if not user or user['role'] not in PROVIDER_PROFILE_FIELDS:
        conn.close()
        return jsonify({'success': False, 'message': 'Provider not found'}), 404

    spec = PROVIDER_PROFILE_FIELDS[user['role']]
    if any(field not in spec['fields'] for field in profile_updates):
        conn.close()
        return jsonify({'success': False, 'message': 'One or more fields cannot be edited'}), 400

    cursor.execute(f"PRAGMA table_info([{spec['table']}])")
    available_columns = {column['name'] for column in cursor.fetchall()}
    if not set(profile_updates).issubset(available_columns):
        conn.close()
        return jsonify({'success': False, 'message': 'This profile needs a database update before it can be edited'}), 409

    updates = []
    values = []
    parsed_updates = {}
    for field, raw_value in profile_updates.items():
        label, kind = spec['fields'][field]
        if kind == 'text':
            if raw_value is not None and not isinstance(raw_value, str):
                conn.close()
                return jsonify({'success': False, 'message': f'{label} must be text'}), 400
            value = (raw_value or '').strip()
            if len(value) > 3000:
                conn.close()
                return jsonify({'success': False, 'message': f'{label} is too long'}), 400
        else:
            try:
                value_number = float(raw_value)
                if not math.isfinite(value_number):
                    raise ValueError
                if kind == 'integer':
                    if not value_number.is_integer() or value_number < 0:
                        raise ValueError
                    value = int(value_number)
                else:
                    if value_number <= 0:
                        raise ValueError
                    value = value_number
            except (TypeError, ValueError):
                conn.close()
                return jsonify({'success': False, 'message': f'Enter a valid {label.lower()}'}), 400
        parsed_updates[field] = value
        updates.append(f'[{field}] = ?')
        values.append(value)

    if user['role'] == 'caterer':
        cursor.execute(f"SELECT min_guests, max_guests FROM [{spec['table']}] WHERE user_id = ?", (user_id,))
        current = cursor.fetchone()
        if not current:
            conn.close()
            return jsonify({'success': False, 'message': 'Provider profile not found'}), 404
        minimum = parsed_updates.get('min_guests', current['min_guests'])
        maximum = parsed_updates.get('max_guests', current['max_guests'])
        if minimum is not None and maximum is not None and minimum > maximum:
            conn.close()
            return jsonify({'success': False, 'message': 'Minimum guests cannot exceed maximum guests'}), 400

    values.append(user_id)
    cursor.execute(f"UPDATE [{spec['table']}] SET {', '.join(updates)} WHERE user_id = ?", values)
    if cursor.rowcount == 0:
        conn.close()
        return jsonify({'success': False, 'message': 'Provider profile not found'}), 404
    conn.commit()
    conn.close()
    return jsonify({'success': True})


# =========================
# Community Content Management
# =========================

@admin_bp.route('/community')
@require_admin
def community():
    """Show posts, reviews, and follow relationships for moderation."""
    search = request.args.get('search', '').strip()
    profile_conn = profile_module.get_probase_db()
    profile_cursor = profile_conn.cursor()
    like = f'%{search}%'
    profile_cursor.execute('''
        SELECT p.id, p.user_id, u.username, p.image_path, p.caption, p.created_at
        FROM posts p LEFT JOIN users u ON u.id = p.user_id
        WHERE ? = '' OR p.caption LIKE ? OR u.username LIKE ?
        ORDER BY p.created_at DESC LIMIT 100
    ''', (search, like, like))
    posts = [dict(row) for row in profile_cursor.fetchall()]
    profile_cursor.execute('''
        SELECT f.id, f.user_id, f.from_user_id, recipient.username AS recipient,
               reviewer.username AS reviewer, f.rating, f.comment, f.created_at
        FROM feedback f
        LEFT JOIN users recipient ON recipient.id = f.user_id
        LEFT JOIN users reviewer ON reviewer.id = f.from_user_id
        WHERE ? = '' OR f.comment LIKE ? OR recipient.username LIKE ? OR reviewer.username LIKE ?
        ORDER BY f.created_at DESC LIMIT 100
    ''', (search, like, like, like))
    reviews = [dict(row) for row in profile_cursor.fetchall()]
    profile_conn.close()

    social_conn = social_module.get_social_db()
    social_cursor = social_conn.cursor()
    social_cursor.execute('''
        SELECT f.id, f.user_id, f.friend_id, f.status, f.created_at,
               source.username AS source_username, target.username AS target_username
        FROM friends f
        LEFT JOIN users source ON source.id = f.user_id
        LEFT JOIN users target ON target.id = f.friend_id
        WHERE ? = '' OR source.username LIKE ? OR target.username LIKE ?
        ORDER BY f.created_at DESC LIMIT 100
    ''', (search, like, like))
    follows = [dict(row) for row in social_cursor.fetchall()]
    social_conn.close()
    return render_template('admin/community.html', posts=posts, reviews=reviews, follows=follows, search=search)


@admin_bp.route('/api/community/<item_type>/<int:item_id>', methods=['DELETE'])
@require_admin
def delete_community_item(item_type, item_id):
    """Remove a selected post, review, or follow relationship."""
    tables = {
        'posts': (profile_module.get_probase_db, 'posts'),
        'reviews': (profile_module.get_probase_db, 'feedback'),
        'follows': (social_module.get_social_db, 'friends'),
    }
    target = tables.get(item_type)
    if not target:
        return jsonify({'success': False, 'message': 'Unsupported community item'}), 404
    conn = target[0]()
    cursor = conn.cursor()
    cursor.execute(f'DELETE FROM [{target[1]}] WHERE id = ?', (item_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    if not deleted:
        return jsonify({'success': False, 'message': 'Community item not found'}), 404
    return jsonify({'success': True})


# =========================
# Communications Management
# =========================

def get_admin_usernames():
    """Return a minimal user-id to username map for admin activity screens."""
    conn = main_db.get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id, username FROM users')
    usernames = {row['id']: row['username'] for row in cursor.fetchall()}
    conn.close()
    return usernames


@admin_bp.route('/communications')
@require_admin
def communications():
    """Review conversations and user notifications with limited admin actions."""
    search = request.args.get('search', '').strip().lower()
    usernames = get_admin_usernames()
    chat_conn = chat_module.get_db()
    chat_cursor = chat_conn.cursor()
    chat_cursor.execute('''
        SELECT c.id, c.user1_id, c.user2_id, c.created_at,
               COUNT(m.id) AS message_count,
               (SELECT m2.text FROM messages m2 WHERE m2.conversation_id = c.id
                ORDER BY m2.created_at DESC, m2.id DESC LIMIT 1) AS last_message,
               (SELECT m2.created_at FROM messages m2 WHERE m2.conversation_id = c.id
                ORDER BY m2.created_at DESC, m2.id DESC LIMIT 1) AS last_message_at
        FROM conversations c LEFT JOIN messages m ON m.conversation_id = c.id
        GROUP BY c.id ORDER BY COALESCE(last_message_at, c.created_at) DESC LIMIT 100
    ''')
    conversations_list = []
    for row in chat_cursor.fetchall():
        item = dict(row)
        item['user1_name'] = usernames.get(item['user1_id'], f"User {item['user1_id']}")
        item['user2_name'] = usernames.get(item['user2_id'], f"User {item['user2_id']}")
        if not search or search in ' '.join(str(item.get(field) or '') for field in (
            'user1_name', 'user2_name', 'last_message', 'id'
        )).lower():
            conversations_list.append(item)
    chat_conn.close()

    notifications_conn = noti_module.get_db()
    notifications_cursor = notifications_conn.cursor()
    notifications_cursor.execute('''
        SELECT id, user_id, title, message, notification_type, priority, is_read, created_at
        FROM notifications ORDER BY created_at DESC LIMIT 200
    ''')
    notifications = []
    for row in notifications_cursor.fetchall():
        item = dict(row)
        item['username'] = usernames.get(item['user_id'], f"User {item['user_id']}")
        if not search or search in ' '.join(str(item.get(field) or '') for field in (
            'username', 'title', 'message', 'notification_type'
        )).lower():
            notifications.append(item)
    notifications_conn.close()
    return render_template(
        'admin/communications.html', conversations=conversations_list,
        notifications=notifications, search=search,
    )


@admin_bp.route('/api/conversations/<int:conversation_id>', methods=['GET'])
@require_admin
def get_admin_conversation(conversation_id):
    """Return messages for an administrator-selected conversation."""
    conn = chat_module.get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT id, user1_id, user2_id FROM conversations WHERE id = ?', (conversation_id,))
    conversation = cursor.fetchone()
    if not conversation:
        conn.close()
        return jsonify({'error': 'Conversation not found'}), 404
    cursor.execute('''
        SELECT id, sender_id, text, is_read, created_at FROM messages
        WHERE conversation_id = ? ORDER BY created_at, id
    ''', (conversation_id,))
    messages = [dict(row) for row in cursor.fetchall()]
    conn.close()
    usernames = get_admin_usernames()
    participants = {
        str(conversation['user1_id']): usernames.get(conversation['user1_id'], f"User {conversation['user1_id']}"),
        str(conversation['user2_id']): usernames.get(conversation['user2_id'], f"User {conversation['user2_id']}"),
    }
    return jsonify({'participants': participants, 'messages': messages})


@admin_bp.route('/api/messages/<int:message_id>', methods=['DELETE'])
@require_admin
def delete_admin_message(message_id):
    """Delete an individual message selected for moderation."""
    conn = chat_module.get_db()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM messages WHERE id = ?', (message_id,))
    deleted = cursor.rowcount
    conn.commit()
    conn.close()
    if not deleted:
        return jsonify({'success': False, 'message': 'Message not found'}), 404
    return jsonify({'success': True})


@admin_bp.route('/api/notifications/<int:notification_id>', methods=['PUT', 'DELETE'])
@require_admin
def manage_admin_notification(notification_id):
    """Change a user's read flag or remove a selected notification."""
    conn = noti_module.get_db()
    cursor = conn.cursor()
    if request.method == 'DELETE':
        cursor.execute('DELETE FROM notifications WHERE id = ?', (notification_id,))
    else:
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get('is_read') not in (0, 1, False, True):
            conn.close()
            return jsonify({'success': False, 'message': 'is_read must be true or false'}), 400
        cursor.execute('''
            UPDATE notifications SET is_read = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
        ''', (int(data['is_read']), notification_id))
    changed = cursor.rowcount
    conn.commit()
    conn.close()
    if not changed:
        return jsonify({'success': False, 'message': 'Notification not found'}), 404
    return jsonify({'success': True})


# =========================
# Booking Management
# =========================

@admin_bp.route('/bookings')
@require_admin
def bookings():
    """List all bookings."""
    status = request.args.get('status', '')

    conn = book_module.get_book_db()
    cursor = conn.cursor()

    query = """
        SELECT b.*, 
               u1.username as booker_username, u1.profile_image as booker_image,
               u2.username as booked_username, u2.profile_image as booked_image, u2.role as booked_role
        FROM bookings b
        LEFT JOIN users u1 ON b.booker_id = u1.id
        LEFT JOIN users u2 ON b.booked_id = u2.id
        WHERE 1=1
    """
    params = []

    if status:
        query += " AND b.status = ?"
        params.append(status)

    query += " ORDER BY b.created_at DESC"
    cursor.execute(query, params)
    bookings_list = [dict(row) for row in cursor.fetchall()]

    conn.close()

    return render_template(
        'admin/bookings.html',
        bookings=bookings_list,
        status=status
    )


@admin_bp.route('/api/bookings/<int:booking_id>', methods=['PUT'])
@require_admin
def update_booking(booking_id):
    """Update non-financial booking states without overriding payment records."""
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({'success': False, 'message': 'Invalid booking update'}), 400
    if 'payout_status' in data or 'daily_rate' in data:
        return jsonify({
            'success': False,
            'message': 'Payout status and saved booking rates cannot be edited here.'
        }), 400
    if data.get('status') == 'paid':
        return jsonify({
            'success': False,
            'message': 'Payment status can only be confirmed by an M-Pesa callback.'
        }), 400
    if 'status' in data and data['status'] not in ('pending', 'accepted', 'declined', 'cancelled'):
        return jsonify({'success': False, 'message': 'Invalid booking status'}), 400
    if 'approval_status' in data and data['approval_status'] not in (
        'not_requested', 'waiting_for_event', 'requested', 'delivery_check_sent', 'approved', 'rejected'
    ):
        return jsonify({'success': False, 'message': 'Invalid service approval status'}), 400

    conn = book_module.get_book_db()
    cursor = conn.cursor()

    updates = []
    values = []
    for field in ['status', 'approval_status']:
        if field in data:
            updates.append(f"{field} = ?")
            values.append(data[field])

    if updates:
        values.append(booking_id)
        cursor.execute(f"UPDATE bookings SET {', '.join(updates)} WHERE id = ?", values)
        conn.commit()

    conn.close()
    return jsonify({'success': True})


# =========================
# UI Settings
# =========================

@admin_bp.route('/ui-settings')
@require_admin
def ui_settings():
    """UI customization page."""
    configs = admin_db.get_all_configs()
    categories = admin_db.get_all_categories()
    return render_template('admin/ui_settings.html', configs=configs, categories=categories)


def _validate_global_theme_value(key, value):
    """Reject unsafe theme values before they can be stored or emitted as CSS."""
    if key == 'site_meta_description':
        return (
            isinstance(value, str)
            and len(value) <= 180
            and all(ord(character) >= 32 for character in value)
        )
    if key in GLOBAL_THEME_DEFAULTS:
        return isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) is not None
    if key == 'font_family':
        return isinstance(value, str) and value in GLOBAL_THEME_FONTS
    if key == 'corner_radius':
        if not isinstance(value, str) or not re.fullmatch(r'\d{1,2}', value):
            return False
        return 0 <= int(value) <= 24
    return True


@admin_bp.route('/api/public/theme.css', methods=['GET'])
def api_public_theme_css():
    """Return validated theme variables used by the shared site stylesheet."""
    configs = admin_db.get_all_configs()
    values = {
        item['key']: item['value']
        for items in configs.values()
        for item in items
    }

    variables = {}
    for key, default in GLOBAL_THEME_DEFAULTS.items():
        value = values.get(key, default)
        if not _validate_global_theme_value(key, value):
            value = default
        variable = '--curyent-' + key.removeprefix('color_').replace('_', '-')
        variables[variable] = value

    font = values.get('font_family', 'system')
    variables['--curyent-font-family'] = GLOBAL_THEME_FONTS.get(font, GLOBAL_THEME_FONTS['system'])
    radius = values.get('corner_radius', '12')
    if not _validate_global_theme_value('corner_radius', radius):
        radius = '12'
    variables['--curyent-corner-radius'] = f'{radius}px'

    css = ':root {\n' + ''.join(f'  {key}: {value};\n' for key, value in variables.items()) + '}\n'
    response = current_app.response_class(css, mimetype='text/css')
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    return response


@admin_bp.route('/api/ui-config', methods=['GET'])
@require_admin
def api_get_ui_config():
    """Get UI config values (admin only)."""
    category = request.args.get('category', '')
    if category:
        configs = admin_db.get_configs_by_category(category)
    else:
        configs = admin_db.get_all_configs()
    return jsonify(configs)


# Public endpoint — used by the live site templates to read UI config
@admin_bp.route('/api/public/ui-config', methods=['GET'])
def api_public_ui_config():
    """Get all UI config values (public, no auth required)."""
    configs = admin_db.get_all_configs()
    # Flatten to key-value dict for easy template access
    flat = {}
    for category, items in configs.items():
        for item in items:
            flat[item['key']] = item['value']
    return jsonify(flat)


@admin_bp.route('/api/ui-config/<key>', methods=['PUT'])
@require_admin
def api_update_ui_config(key):
    """Update a UI config value."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'A settings object is required.'}), 400
    value = data.get('value', '')
    if not _validate_global_theme_value(key, value):
        return jsonify({'success': False, 'error': 'Invalid theme setting value.'}), 400
    admin_db.update_config(key, value)
    return jsonify({'success': True})


@admin_bp.route('/api/ui-config/batch', methods=['PUT'])
@require_admin
def api_update_ui_config_batch():
    """Update multiple UI config values at once."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'A settings object is required.'}), 400
    if any(not _validate_global_theme_value(key, value) for key, value in data.items()):
        return jsonify({'success': False, 'error': 'One or more theme setting values are invalid.'}), 400
    for key, value in data.items():
        admin_db.update_config(key, value)
    return jsonify({'success': True})


# =========================
# System Management
# =========================

@admin_bp.route('/system')
@require_admin
def system():
    """System management page."""
    return render_template('admin/system.html', health=get_system_health())


def get_system_health():
    """Return read-only database integrity and required project-folder status."""
    database_checks = [
        ('curyent.db', main_db.get_db, main_db.DB_PATH),
        ('booking.db', book_module.get_book_db, book_module.BOOK_DB_PATH),
        ('probase.db', profile_module.get_probase_db, profile_module.PROBASE_DB_PATH),
        ('chatbase.db', chat_module.get_db, chat_module.CHAT_DB_PATH),
        ('notibase.db', noti_module.get_db, noti_module.NOTI_DB_PATH),
        ('admin.db', admin_db.get_db, admin_db.ADMIN_DB_PATH),
        ('social.db', social_module.get_social_db, social_module.SOCIAL_DB_PATH),
    ]
    databases = []
    for name, get_connection, database_path in database_checks:
        connection = None
        healthy = False
        if os.path.isfile(database_path):
            try:
                connection = get_connection()
                result = connection.execute('PRAGMA quick_check').fetchone()
                healthy = bool(result and result[0] == 'ok')
            except (OSError, sqlite3.Error):
                healthy = False
            finally:
                if connection is not None:
                    connection.close()
        databases.append({'name': name, 'healthy': healthy})

    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    required_paths = (
        ('Templates', 'templates', True),
        ('Static assets', 'static', True),
        ('Database storage', 'base', True),
        ('Site logo', 'logo.png', False),
    )
    project_paths = []
    for label, relative_path, is_directory in required_paths:
        full_path = os.path.join(project_root, relative_path)
        available = os.path.isdir(full_path) if is_directory else os.path.isfile(full_path)
        project_paths.append({'label': label, 'available': available})

    return {'databases': databases, 'project_paths': project_paths}


@admin_bp.route('/backup/databases')
@require_admin
def download_database_backup():
    """Stream a consistent snapshot of each SQLite database as a private archive."""
    database_files = [
        ('curyent.db', main_db.DB_PATH),
        ('booking.db', book_module.BOOK_DB_PATH),
        ('probase.db', profile_module.PROBASE_DB_PATH),
        ('chatbase.db', chat_module.CHAT_DB_PATH),
        ('notibase.db', noti_module.NOTI_DB_PATH),
        ('admin.db', admin_db.ADMIN_DB_PATH),
        ('social.db', social_module.SOCIAL_DB_PATH),
    ]
    archive = BytesIO()
    try:
        with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as zip_file:
            for name, database_path in database_files:
                if not os.path.isfile(database_path):
                    raise FileNotFoundError(name)
                source = sqlite3.connect(database_path)
                snapshot = sqlite3.connect(':memory:')
                try:
                    source.backup(snapshot)
                    zip_file.writestr(f'databases/{name}', snapshot.serialize())
                finally:
                    snapshot.close()
                    source.close()
    except (OSError, sqlite3.Error, ValueError):
        return jsonify({'error': 'Database backup could not be created. No backup file was downloaded.'}), 500

    archive.seek(0)
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    response = send_file(
        archive,
        mimetype='application/zip',
        as_attachment=True,
        download_name=f'curyent-database-backup-{timestamp}.zip',
        max_age=0,
    )
    response.headers['Cache-Control'] = 'private, no-store, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    return response


@admin_bp.route('/api/reset-databases', methods=['POST'])
@require_admin
def api_reset_databases():
    """Reset all databases."""
    try:
        from curyent import reset_all_databases
        success, failed = reset_all_databases()
        result = {
            'success': not failed,
            'reset_success': success,
            'reset_failed': failed,
            'reset_preserved': ['admin.db (admin access and UI settings)'],
        }
        if failed:
            result['error'] = 'Reset incomplete. Some data may remain; review the failed items.'
            return jsonify(result), 500
        return jsonify(result)
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@admin_bp.route('/api/ui-config/reset', methods=['POST'])
@require_admin
def api_reset_ui_config():
    """Reset all UI config to defaults."""
    try:
        # Delete and recreate the ui_config table
        conn = admin_db.get_db()
        cursor = conn.cursor()
        cursor.execute('DROP TABLE IF EXISTS ui_config')
        conn.commit()
        conn.close()
        admin_db.init_db()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500
