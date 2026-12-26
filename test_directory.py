import unittest
import xml.etree.ElementTree as ET
from directory import build, PUBLIC, ROOT


class DirectoryTests(unittest.TestCase):
    def test_catalog_is_current(self):
        for name, content in build().items():
            self.assertEqual(content, (PUBLIC / name).read_text(), 'Run python directory.py')

    def test_sitemap(self):
        tree = ET.parse(PUBLIC / 'sitemap.xml')
        urls = {item.text for item in tree.findall('.//{*}loc')}
        self.assertEqual(urls, {ROOT, ROOT + 'classrooms.html'})
        self.assertIn(ROOT + 'sitemap.xml', (PUBLIC / 'robots.txt').read_text())
