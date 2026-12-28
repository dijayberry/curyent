import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class HomeSlideshowTests(unittest.TestCase):
    def test_mobile_slideshow_starts_with_a_visible_active_card(self):
        script = (ROOT / 'static' / 'js' / 'home.js').read_text(encoding='utf-8')
        styles = (ROOT / 'static' / 'css' / 'home.css').read_text(encoding='utf-8')

        self.assertGreaterEqual(
            script.count("card.classList.add('active');"),
            2,
        )
        self.assertIn('.slide-track .profile-card.active {', styles)
        self.assertIn('opacity: 1;', styles)

    def test_empty_slideshow_prompt_links_to_role_selection(self):
        script = (ROOT / 'static' / 'js' / 'home.js').read_text(encoding='utf-8')
        styles = (ROOT / 'static' / 'css' / 'home.css').read_text(encoding='utf-8')

        self.assertIn("document.createElement('a')", script)
        self.assertIn('signupLink.href = registrationPath || \'/role\'', script)
        self.assertIn("signupLink.textContent = 'Be the first to sign up!'", script)
        self.assertIn('createEmptyState(section.label, section.icon, section.signupPath)', script)
        for signup_path in (
            "signupPath: '/account/djs'",
            "signupPath: '/account/venue'",
            "signupPath: '/account/photographer'",
            "signupPath: '/account/tents'",
            "signupPath: '/account/caterer'",
        ):
            self.assertIn(signup_path, script)
        self.assertIn('.empty-state-signup', styles)


if __name__ == '__main__':
    unittest.main()