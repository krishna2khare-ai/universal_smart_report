import unittest

from app.services.smart_report.web_crawler.crawler import extract_medlineplus_page


class ExtractorV2Tests(unittest.TestCase):
    def test_keeps_short_list_items_and_headings(self):
        html = b"""
        <html><body><main><h1>Sample Test</h1><h2>Symptoms</h2>
        <p>Symptoms may include:</p>
        <ul><li>Fever</li><li>Headache</li><li>Vomiting</li></ul>
        </main></body></html>
        """
        title, content, _ = extract_medlineplus_page(html, "https://medlineplus.gov/lab-tests/sample/")
        self.assertEqual(title, "Sample Test")
        self.assertIn("- Fever", content)
        self.assertIn("- Headache", content)
        self.assertIn("- Vomiting", content)
        self.assertIn("## Symptoms", content)

    def test_nested_list_items_are_not_lost(self):
        html = b"""
        <html><body><main><h1>Sample Test</h1><ul>
        <li>Primary item<ul><li>Nested A</li><li>Nested B</li></ul></li>
        </ul></main></body></html>
        """
        _, content, _ = extract_medlineplus_page(html, "https://medlineplus.gov/lab-tests/sample/")
        self.assertIn("- Primary item", content)
        self.assertIn("  - Nested A", content)
        self.assertIn("  - Nested B", content)

    def test_exact_duplicate_paragraph_is_suppressed(self):
        html = b"""
        <html><body><main><h1>Sample Test</h1>
        <p>Repeated source paragraph.</p><p>Repeated source paragraph.</p>
        </main></body></html>
        """
        _, content, _ = extract_medlineplus_page(html, "https://medlineplus.gov/lab-tests/sample/")
        self.assertEqual(content.count("Repeated source paragraph."), 1)

    def test_source_wording_and_order_are_preserved(self):
        html = b"""
        <html><body><main><h1>Sample Test</h1><h2>Preparation</h2>
        <p>Do not stop taking any medicines unless your provider tells you to.</p>
        <h2>Risks</h2><p>There is very little risk.</p></main></body></html>
        """
        _, content, _ = extract_medlineplus_page(html, "https://medlineplus.gov/lab-tests/sample/")
        self.assertLess(content.index("Preparation"), content.index("Do not stop"))
        self.assertLess(content.index("Do not stop"), content.index("Risks"))


if __name__ == "__main__":
    unittest.main()
