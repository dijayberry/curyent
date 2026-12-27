import re
import unittest
from html.parser import HTMLParser
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TERMS_PAGES = (
    'templates/account/client.html',
    'templates/account/djs.html',
    'templates/account/venue.html',
    'templates/account/photographer.html',
    'templates/account/tents.html',
    'templates/account/caterer.html',
    'templates/account/logi.html',
    'templates/book/booking.html',
    'templates/chat/chat.html',
    'templates/home/home.html',
    'templates/notifications/notifications.html',
    'templates/profile/profile.html',
    'templates/social/friends.html',
    'templates/social/review.html',
)
REGISTRATION_PAGES = (
    'templates/account/client.html',
    'templates/account/djs.html',
    'templates/account/venue.html',
    'templates/account/photographer.html',
    'templates/account/tents.html',
    'templates/account/caterer.html',
)


class TermsTextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.content_depth = 0
        self.text = []

    def handle_starttag(self, tag, attrs):
        if self.content_depth:
            self.content_depth += 1
        elif dict(attrs).get('id') == 'terms-content':
            self.content_depth = 1

    def handle_endtag(self, tag):
        if self.content_depth:
            self.content_depth -= 1

    def handle_data(self, data):
        if self.content_depth:
            self.text.append(data)


class TermsModalTests(unittest.TestCase):
    def test_terms_document_has_at_least_1900_words(self):
        partial = (PROJECT_ROOT / 'templates' / 'terms_modal.html').read_text(encoding='utf-8')
        parser = TermsTextParser()
        parser.feed(partial)
        words = re.findall(r"\b[\w]+(?:[’'-][\w]+)*\b", ' '.join(parser.text), flags=re.UNICODE)
        self.assertGreaterEqual(len(words), 1900)

    def test_all_terms_links_use_the_shared_document(self):
        for template_name in TERMS_PAGES:
            with self.subTest(template=template_name):
                template = (PROJECT_ROOT / template_name).read_text(encoding='utf-8')
                self.assertIn("{% include 'terms_modal.html' %}", template)
                self.assertNotIn('id="termsModal"', template)

    def test_registration_acceptance_is_explicit_and_checks_the_checkbox(self):
        partial = (PROJECT_ROOT / 'templates' / 'terms_modal.html').read_text(encoding='utf-8')
        script = (PROJECT_ROOT / 'static' / 'js' / 'terms.js').read_text(encoding='utf-8')
        self.assertIn('I Understand &amp; Agree', partial)
        self.assertIn('agreementCheckbox.checked = true', script)

        for template_name in REGISTRATION_PAGES:
            with self.subTest(template=template_name):
                template = (PROJECT_ROOT / template_name).read_text(encoding='utf-8')
                self.assertIn('id="terms-agree"', template)
                self.assertIn('I have read, understand, and agree', template)

    def test_print_and_download_actions_are_available_before_the_terms_text(self):
        partial = (PROJECT_ROOT / 'templates' / 'terms_modal.html').read_text(encoding='utf-8')
        self.assertLess(partial.index('id="termsPrint"'), partial.index('id="terms-content"'))
        self.assertLess(partial.index('id="termsDownload"'), partial.index('id="terms-content"'))

        script = (PROJECT_ROOT / 'static' / 'js' / 'terms.js').read_text(encoding='utf-8')
        self.assertIn('window.print()', script)
        self.assertIn('CURYENT_Terms_and_Conditions.txt', script)

    def test_device_account_pass_terms_disclose_price_duration_and_browser_profile_limit(self):
        partial = (PROJECT_ROOT / 'templates' / 'terms_modal.html').read_text(encoding='utf-8')

        self.assertIn('KSh 133', partial)
        self.assertIn('30-day pass', partial)
        self.assertIn('does not renew automatically', partial)
        self.assertIn('browser-profile cookie', partial)
        self.assertIn('existing accounts remain available for sign-in', partial)


if __name__ == '__main__':
    unittest.main()