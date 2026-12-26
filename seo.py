from flask import Blueprint, redirect, request


seo_bp = Blueprint('seo', __name__)
CANONICAL_SITE_URL = 'https://www.curyent.com'


def canonical_domain_redirect():
    host = request.host.partition(':')[0].lower()
    if host == 'curyent.com':
        path = request.full_path
        if path.endswith('?'):
            path = path[:-1]
        return redirect(f'{CANONICAL_SITE_URL}{path}', code=308)


@seo_bp.route('/robots.txt')
def robots_txt():
    return (
        f'User-agent: *\nAllow: /\nSitemap: {CANONICAL_SITE_URL}/sitemap.xml\n',
        200,
        {'Content-Type': 'text/plain; charset=utf-8'},
    )


@seo_bp.route('/favicon.ico')
def favicon():
    return redirect('/static/icons/curyent-192.png', code=301)


@seo_bp.route('/sitemap.xml')
def sitemap_xml():
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f'<url><loc>{CANONICAL_SITE_URL}/</loc></url>'
        '</urlset>',
        200,
        {'Content-Type': 'application/xml; charset=utf-8'},
    )