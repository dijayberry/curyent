import os
from flask import Flask, render_template, send_from_directory, session, request, jsonify
import templates.account.db as account_db
from templates.account import account_bp
from templates.book import book_bp
from templates.profile import profile_bp
from templates.chat import chat_bp
from templates.notifications import notifications_bp
from templates.admin import admin_bp
from templates.social import social_bp
from seo import (
    DEFAULT_SITE_META_DESCRIPTION,
    apply_site_meta_description,
    canonical_domain_redirect,
    seo_bp,
)
from analytics import install_analytics_tracking

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY')
if not app.secret_key:
    raise RuntimeError('Set a unique, random SECRET_KEY before starting CURYENT.')
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.environ.get(
    'WEBAUTHN_ORIGIN', 'https://www.curyent.com'
).startswith('https://')
app.register_blueprint(account_bp)
app.register_blueprint(book_bp)
app.register_blueprint(profile_bp)
app.register_blueprint(chat_bp)
app.register_blueprint(notifications_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(social_bp)
app.register_blueprint(seo_bp)
app.before_request(canonical_domain_redirect)


@app.after_request
def inject_page_loader(response):
    """Apply site-wide metadata and inject the page loader into HTML responses."""
    if response.content_type and 'text/html' in response.content_type:
        try:
            html = response.get_data(as_text=True)

            try:
                from templates.admin.admin_db import get_config

                description = get_config('site_meta_description') or DEFAULT_SITE_META_DESCRIPTION
                html = apply_site_meta_description(html, description)
            except Exception:
                pass

            # Only inject the loader for non-admin pages (admin has its own styling)
            path = request.path
            if not path.startswith('/admin') and not path.startswith('/friends') and not path.startswith('/review') and not path.startswith('/api/friends'):
                loader_css = '<link rel="stylesheet" href="/static/css/loader.css">'
                loader_js = r'<script src="/static/js/loader.js"></script>'

                # Inject CSS right before </head>
                if '</head>' in html:
                    html = html.replace('</head>', loader_css + '\n</head>')

                # Inject JS right after <body>
                if '<body>' in html:
                    html = html.replace('<body>', '<body>' + loader_js)

            response.set_data(html.encode('utf-8'))
        except Exception:
            # If injection fails, continue with the original response.
            pass
    return response


install_analytics_tracking(app, account_db.record_site_page_view)

@app.route('/')
def home():
    user_id = session.get('user_id')
    username = session.get('username', '')
    location = ''
    profile_image = ''
    title = ''
    if user_id:
        import templates.account.db as db
        conn = db.get_db()
        cursor = conn.cursor()
        cursor.execute('SELECT location, profile_image, title FROM users WHERE id = ?', (user_id,))
        row = cursor.fetchone()
        if row:
            location = row['location'] or ''
            profile_image = row['profile_image'] or ''
            title = row['title'] or ''
        conn.close()

    # Load UI config from admin.db for dynamic home page
    import templates.admin.admin_db as admin_db
    ui_config = {}
    try:
        all_configs = admin_db.get_all_configs()
        for category, items in all_configs.items():
            for item in items:
                ui_config[item['key']] = item['value']
    except Exception:
        pass

    return render_template('home/home.html', logged_in=user_id is not None, user_id=user_id, username=username, location=location, profile_image=profile_image, title=title, ui=ui_config)



@app.route('/logo.png')
def serve_logo():
    return send_from_directory(os.path.dirname(__file__), 'logo.png', mimetype='image/png')


@app.route('/service-worker.js')
def serve_service_worker():
    response = send_from_directory(app.static_folder, 'service-worker.js', mimetype='application/javascript')
    response.headers['Cache-Control'] = 'no-cache'
    return response


@app.route('/api/search')
def api_search():
    """Search users by name, location, or role across all roles."""
    query = request.args.get('q', '').strip().lower()
    
    if not query or len(query) < 1:
        return jsonify({'success': True, 'users': []})
    
    import templates.account.db as db
    conn = db.get_db()
    cursor = conn.cursor()
    
    # Search across all users by username, location, title, or role
    cursor.execute('''
        SELECT id, username, location, profile_image, title, role
        FROM users
        WHERE is_active = 1 AND (
           LOWER(username) LIKE ?
           OR LOWER(location) LIKE ?
           OR LOWER(COALESCE(title, '')) LIKE ?
           OR LOWER(role) LIKE ?
        )
        ORDER BY CASE
            WHEN LOWER(username) = ? THEN 0
            WHEN LOWER(username) LIKE ? THEN 1
            ELSE 2
        END, username ASC
        LIMIT 20
    ''', (f'%{query}%', f'%{query}%', f'%{query}%', f'%{query}%', query, f'{query}%'))
    
    users = []
    for row in cursor.fetchall():
        users.append({
            'id': row['id'],
            'username': row['username'],
            'location': row['location'] or '',
            'profile_image': row['profile_image'] or '',
            'title': row['title'] or '',
            'role': row['role'] or '',
        })
    
    conn.close()
    return jsonify({'success': True, 'users': users})


@app.route('/api/users-by-role')
def api_users_by_role():
    """Fetch users by role with their profile data for the home page sections."""
    role = request.args.get('role', '')
    limit = request.args.get('limit', 100, type=int)
    
    if not role:
        return jsonify({'success': False, 'error': 'Role parameter required'}), 400
    
    # Map role names to their equipment/price tables
    role_price_map = {
        'dj': ('dj_equipment', 'total_per_event'),
        'venue': ('event_venues', 'daily_rate'),
        'event': ('event_venues', 'daily_rate'),
        'photographer': ('photographer_profiles', 'daily_rate'),
        'tent': ('tent_inventory', 'daily_rate'),
        'tents': ('tent_inventory', 'daily_rate'),
        'caterer': ('caterer_profiles', 'daily_rate'),
    }
    
    table_name, price_column = role_price_map.get(role, (None, None))
    if not table_name:
        return jsonify({'success': False, 'error': 'Invalid role'}), 400

    import templates.account.db as db

    # Get users from curyent.db
    main_conn = db.get_db()
    main_cursor = main_conn.cursor()

    # Handle both 'event' and 'venue' roles, and both 'tents' and 'tent' roles
    role_conditions = ['u.is_active = 1']
    role_params = []
    if role in ('venue', 'event'):
        role_conditions.append("u.role IN ('venue', 'event')")
    elif role in ('tent', 'tents'):
        role_conditions.append("u.role IN ('tent', 'tents')")
    else:
        role_conditions.append("u.role = ?")
        role_params.append(role)
    current_user_id = session.get('user_id')
    if current_user_id is not None:
        role_conditions.append('u.id != ?')
        role_params.append(current_user_id)

    role_where = ' AND '.join(role_conditions)
    main_cursor.execute(f'''
        SELECT id, username, location, profile_image, title
        FROM users u
        WHERE {role_where}
        ORDER BY u.created_at DESC
        LIMIT ?
    ''', role_params + [limit])
    users_rows = main_cursor.fetchall()

    users = []
    for row in users_rows:
        user_id = row['id']
        price = None
        try:
            if role in ('tent', 'tents'):
                main_cursor.execute(
                    'SELECT daily_rate, total_tents FROM tent_inventory WHERE user_id = ?', (user_id,)
                )
            else:
                main_cursor.execute(f'SELECT {price_column} FROM {table_name} WHERE user_id = ?', (user_id,))
            price_row = main_cursor.fetchone()
            if price_row:
                if role in ('tent', 'tents'):
                    if price_row[0] and price_row[1] and price_row[1] > 0:
                        price = price_row[0] * price_row[1]
                else:
                    price = price_row[0]
        except Exception:
            pass

        users.append({
            'id': user_id,
            'username': row['username'],
            'location': row['location'] or '',
            'profile_image': row['profile_image'] or '',
            'title': row['title'] or '',
            'price': price,
        })

    main_conn.close()
    return jsonify({'success': True, 'users': users})


def reset_all_databases():
    """Reset all databases to a clean state. Handles locked files gracefully."""
    import templates.account.db as main_db
    import templates.book.book as book_module
    import templates.profile.profile as profile_module
    import templates.chat.chat as chat_module
    import templates.notifications.noti as noti_module
    import templates.social.social as social_module
    import glob
    import time

    # Retry logic for locked database files
    max_retries = 3
    retry_delay = 1

    def safe_reset(reset_func, name):
        """Try to reset a database with retries for locked files."""
        last_error = None
        for attempt in range(max_retries):
            try:
                reset_func()
                return True, name
            except PermissionError as error:
                last_error = error
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
            except Exception as error:
                return False, f'{name}: {error}'
        return False, f'{name}: {last_error}'

    results = []
    results.append(safe_reset(main_db.reset_db, "curyent.db"))
    results.append(safe_reset(book_module.reset_book_db, "booking.db"))
    results.append(safe_reset(profile_module.reset_probase_db, "probase.db"))
    results.append(safe_reset(chat_module.reset_db, "chatbase.db"))
    results.append(safe_reset(noti_module.reset_db, "notibase.db"))
    results.append(safe_reset(social_module.reset_social_db, "social.db"))

    # Clear uploaded files
    upload_dir = os.path.join(os.path.dirname(__file__), 'static', 'uploads')
    upload_files = glob.glob(os.path.join(upload_dir, '*'))
    for f in upload_files:
        try:
            os.remove(f)
        except OSError as error:
            results.append((False, f"static/uploads/{os.path.basename(f)}: {error}"))

    # Ensure uploads directory exists for future uploads
    try:
        os.makedirs(upload_dir, exist_ok=True)
    except OSError as error:
        results.append((False, f"static/uploads directory: {error}"))

    # Return summary
    success = [name for ok, name in results if ok]
    failed = [name for ok, name in results if not ok]
    return success, failed


# =========================
# Payout Scheduler — pays provider 2 hours before event end time
# =========================

def check_and_process_event_payouts():
    """
    Background thread that runs every minute to check for bookings
    where the event end time is 2 hours away, and triggers B2C payout.
    """
    import time
    while True:
        try:
            process_due_event_payouts()
        except Exception as e:
            print(f'[Payout Scheduler] Error in payout check cycle: {e}')

        # Wait 60 seconds before next check
        time.sleep(60)


def process_due_event_payouts(now=None):
    """Run one payout scheduling cycle using the isolated scheduler module."""
    from templates.book.scheduler import process_due_event_payouts as process_cycle
    return process_cycle(now)


def start_payout_scheduler():
    """Start the payout scheduler as a background daemon thread."""
    import threading
    scheduler_thread = threading.Thread(
        target=check_and_process_event_payouts,
        daemon=True
    )
    scheduler_thread.start()
    print('[Payout Scheduler] Started — checking every minute for payouts 2 hours before event end')


def init_all_databases():
    """Initialize all databases. Called at startup for both development and production."""
    import templates.account.db as main_db
    main_db.init_db()

    import templates.book.book as book_module
    book_module.ensure_book_db_initialized()

    import templates.profile.profile as profile_module
    profile_module.ensure_probase_initialized()

    import templates.notifications.noti as noti_module
    noti_module.init_db()

    import templates.chat.chat as chat_module
    chat_module.init_db()

    import templates.admin.admin_db as admin_db
    admin_db.init_db()

    import templates.social.social as social_module
    social_module.init_social_db()


# Initialize databases at module level so Gunicorn can import and start the app
init_all_databases()


if __name__ == "__main__":
    start_payout_scheduler()
    # Use use_reloader=False to avoid database lock issues with Flask's debug reloader
    app.run(debug=True, use_reloader=False)
