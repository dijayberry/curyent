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


if __name__ == '__main__':
    unittest.main()