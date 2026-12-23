import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import validate_jsonld as v  # noqa: E402


def check(node, body=""):
    node = {"@context": "https://schema.org", **node}
    html = f"<html><head></head><body>{body}</body></html>"
    return v.validate_html(html, json.dumps(node))["findings"]


def messages(findings, level="error"):
    return " | ".join(f["message"] for f in findings if f["level"] == level)


class Fixtures(unittest.TestCase):
    def load(self, name):
        return v.validate_html((HERE / "fixtures" / name).read_text(encoding="utf-8"))

    def test_good_page_is_clean(self):
        result = self.load("product-good.html")
        self.assertEqual(result["types"], ["Product", "BreadcrumbList"])
        self.assertEqual([f for f in result["findings"] if f["level"] != "info"], [])

    def test_bad_page(self):
        errors = messages(self.load("product-bad.html")["findings"])
        for text in ("invalid JSON", "'4.9' does not appear", "'3120' does not appear",
                     "not a plain number", "ISO 4217", "not an ISO 8601 date", "absolute http(s) URL"):
            self.assertIn(text, errors)

    def test_exit_codes(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(v.main([str(HERE / "fixtures/product-good.html")]), 0)
            self.assertEqual(v.main([str(HERE / "fixtures/product-bad.html")]), 1)
            self.assertEqual(v.main([str(HERE / "fixtures/absent.html")]), 2)


class Rules(unittest.TestCase):
    def test_required_properties(self):
        self.assertIn("name", messages(check({"@type": "WebSite", "url": "https://example.com/"})))
        self.assertIn("review or aggregateRating or offers",
                      messages(check({"@type": "Product", "name": "A"})))
        self.assertEqual(messages(check({"@type": "Organization"})), "")

    def test_subtype_uses_parent_rules(self):
        self.assertIn("address", messages(check({"@type": "Restaurant", "name": "A"})))

    def test_address_found_through_id(self):
        graph = {"@graph": [
            {"@type": "Event", "name": "Talk", "startDate": "2027-01-10",
             "location": {"@id": "#hall"}},
            {"@type": "Place", "@id": "#hall", "address": "1 Main St"}]}
        self.assertEqual(messages(check(graph)), "")

    def test_context_and_type(self):
        self.assertIn("@context", messages(check({"@context": "https://example.com", "@type": "WebSite"})))
        self.assertIn("missing @type", messages(check({"name": "A"})))

    def test_breadcrumb(self):
        errors = messages(check({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "A"},
            {"@type": "ListItem", "position": 3, "name": "B"}]}))
        self.assertIn("no item URL", errors)
        self.assertIn("expected 2", errors)

    def test_dates(self):
        self.assertIsNone(v.date_problem("2026-02-28"))
        self.assertIsNone(v.date_problem("2026-02-28T10:00:00+07:00"))
        self.assertEqual(v.date_problem("2026-02-28T10:00"), "timezone")
        self.assertIn("real", v.date_problem("2026-02-30"))
        self.assertIn("ISO", v.date_problem("Feb 28, 2026"))

    def test_duration(self):
        base = {"@type": "VideoObject", "name": "A", "uploadDate": "2026-01-01",
                "thumbnailUrl": "https://example.com/a.jpg"}
        self.assertEqual(messages(check({**base, "duration": "PT1M54S"})), "")
        for bad in ("1:54", "PT", "P"):
            self.assertIn("duration", messages(check({**base, "duration": bad})))

    def test_rating_range(self):
        product = {"@type": "Product", "name": "A", "aggregateRating": {
            "@type": "AggregateRating", "ratingValue": 9, "ratingCount": 3}}
        self.assertIn("outside", messages(check(product, "9 3")))

    def test_self_serving_reviews(self):
        shop = {"@type": "Store", "name": "A", "address": "B", "aggregateRating": {
            "@type": "AggregateRating", "ratingValue": 5, "ratingCount": 3}}
        self.assertIn("not eligible", messages(check(shop, "5 3"), "warning"))


class Grounding(unittest.TestCase):
    def test_number_formats(self):
        numbers = v.page_numbers("Rp 1.250.000 or 19,90 or $1,299.50")
        for expected in ("1250000", "19.9", "1299.5"):
            self.assertIn(v.to_decimal(expected), numbers)

    def test_author(self):
        article = {"@type": "Article", "author": {"@type": "Person", "name": "Dana Reed"}}
        self.assertIn("Dana Reed", messages(check(article, "By staff"), "warning"))
        self.assertEqual(messages(check(article, "By Dana  Reed"), "warning"), "")

    def test_phone_ignores_formatting(self):
        shop = {"@type": "Store", "name": "A", "address": "B", "telephone": "+1-202-555-0143"}
        self.assertEqual(messages(check(shop, "(202) 555-0143"), "warning"), "")

    def test_css_hidden_text_is_not_visible(self):
        product = {"@type": "Product", "name": "A", "offers": {
            "@type": "Offer", "price": 77, "priceCurrency": "USD"}}
        self.assertIn("77", messages(check(product, '<p style="display: none">77</p>')))


if __name__ == "__main__":
    unittest.main()
