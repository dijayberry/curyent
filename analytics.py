"""Small privacy-minimal helpers for the admin site's traffic reporting."""

import re
import secrets


BOT_USER_AGENT_MARKERS = (
    'bot', 'crawler', 'spider', 'slurp', 'facebookexternalhit', 'preview',
)
EXCLUDED_PATH_PREFIXES = ('/admin', '/api', '/static', '/assets')
EXCLUDED_PATHS = {
    '/favicon.ico', '/robots.txt', '/sitemap.xml', '/service-worker.js',
}


def should_track_page_view(method, path, status_code, content_type, user_agent):
    """Return true only for successful public HTML page loads, not assets or known bots."""
    if method.upper() != 'GET' or status_code != 200:
        return False
    if not content_type or 'text/html' not in content_type.lower():
        return False

    normalized_path = (path or '/').lower()
    if normalized_path in EXCLUDED_PATHS or normalized_path.startswith(EXCLUDED_PATH_PREFIXES):
        return False

    user_agent = (user_agent or '').lower()
    return not any(marker in user_agent for marker in BOT_USER_AGENT_MARKERS)


def record_page_view_request(method, path, status_code, content_type, user_agent,
                             visitor_id, record_page_view):
    """Record an eligible request and return a new cookie value when needed."""
    if not should_track_page_view(method, path, status_code, content_type, user_agent):
        return None

    has_valid_cookie = bool(re.fullmatch(r'[A-Za-z0-9_-]{20,128}', visitor_id or ''))
    if not has_valid_cookie:
        visitor_id = secrets.token_urlsafe(24)
    record_page_view(visitor_id)
    return None if has_valid_cookie else visitor_id


def install_analytics_tracking(app, record_page_view):
    """Install a Flask response hook that records views and issues the anonymous cookie."""
    from flask import request

    @app.after_request
    def track_site_page_view(response):
        cookie_name = 'curyent_analytics_visitor'
        try:
            new_visitor_id = record_page_view_request(
                request.method, request.path, response.status_code, response.content_type,
                request.user_agent.string, request.cookies.get(cookie_name), record_page_view,
            )
        except Exception:
            return response

        if new_visitor_id:
            response.set_cookie(
                cookie_name, new_visitor_id, max_age=30 * 24 * 60 * 60,
                httponly=True, secure=request.is_secure, samesite='Lax', path='/',
            )
        return response

    return track_site_page_view