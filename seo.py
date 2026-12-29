import html
import re

from flask import Blueprint, redirect, request


seo_bp = Blueprint('seo', __name__)
CANONICAL_SITE_URL = 'https://www.curyent.com'
DEFAULT_SITE_META_DESCRIPTION = (
    'Find and book trusted DJs, venues, photographers, tent rentals, and caterers for events across Kenya.'
)


def apply_site_meta_description(document, description):
    """Set the shared description on an HTML document that has a head section."""
    safe_description = html.escape(description, quote=True)
    meta_tag = f'<meta name="description" content="{safe_description}">'
    description_tag = re.compile(
        r'<meta\b(?=[^>]*\bname\s*=\s*(?:"description"|\'description\'|description\b))[^>]*>',
        re.IGNORECASE,
    )
    if description_tag.search(document):
        return description_tag.sub(meta_tag, document, count=1)

    head_close = re.search(r'</head\s*>', document, re.IGNORECASE)
    if not head_close:
        return document
    return document[:head_close.start()] + meta_tag + '\n' + document[head_close.start():]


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