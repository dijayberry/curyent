import json
import re
import unittest
from pathlib import Path

from flask import Flask

from seo import canonical_domain_redirect, seo_bp


class SeoEndpointTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.register_blueprint(seo_bp)
        app.before_request(canonical_domain_redirect)
        self.client = app.test_client()

    def test_robots_txt_advertises_sitemap(self):
        response = self.client.get('/robots.txt')

        self.assertEqual(response.status_code, 200)
        self.assertIn('text/plain', response.content_type)
        self.assertIn('Sitemap: https://www.curyent.com/sitemap.xml', response.get_data(as_text=True))

    def test_sitemap_contains_canonical_homepage(self):
        response = self.client.get('/sitemap.xml')

        self.assertEqual(response.status_code, 200)
        self.assertIn('application/xml', response.content_type)
        self.assertIn('<loc>https://www.curyent.com/</loc>', response.get_data(as_text=True))

    def test_favicon_ico_redirects_to_brand_image(self):
        response = self.client.get('/favicon.ico')

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.headers['Location'], '/static/icons/curyent-192.png')

    def test_bare_domain_redirects_to_https_www_and_keeps_query(self):
        response = self.client.get('/path?ref=search', headers={'Host': 'curyent.com'})

        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers['Location'], 'https://www.curyent.com/path?ref=search')

    def test_homepage_declares_search_brand_metadata(self):
        template_path = Path(__file__).parents[1] / 'templates' / 'home' / 'home.html'
        template = template_path.read_text(encoding='utf-8')

        self.assertIn('rel="canonical" href="https://www.curyent.com/"', template)
        self.assertIn('sizes="192x192" href="/favicon.ico"', template)
        self.assertIn('og:image', template)
        structured_data = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            template,
            re.DOTALL,
        )
        self.assertIsNotNone(structured_data)
        schema = json.loads(structured_data.group(1))
        organization = next(item for item in schema['@graph'] if item['@type'] == 'Organization')
        self.assertEqual(organization['name'], 'CURYENT')
        self.assertEqual(organization['logo']['width'], 512)


if __name__ == '__main__':
    unittest.main()