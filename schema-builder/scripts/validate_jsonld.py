#!/usr/bin/env python3
"""Validate JSON-LD against required properties and against the visible page.

Usage:
  validate_jsonld.py page.html
  validate_jsonld.py https://example.com/page
  validate_jsonld.py page.html --jsonld draft.json     # check a draft before pasting it
  validate_jsonld.py ./site --format json

Exit codes: 0 no errors, 1 errors found, 2 a target could not be read.
Standard library only. Python 3.9+.
"""
import argparse
import json
import re
import sys
import urllib.request
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path

USER_AGENT = "Mozilla/5.0 (compatible; schema-builder/0.1)"
MAX_BYTES = 10 * 1024 * 1024
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
NOT_VISIBLE = {"script", "style", "template", "noscript", "head"}

# "a|b" means at least one of them. Sources are listed in references/types.md.
REQUIRED = {
    "Organization": [],
    "LocalBusiness": ["name", "address"],
    "WebSite": ["name", "url"],
    "BreadcrumbList": ["itemListElement"],
    "Article": [],
    "Product": ["name", "review|aggregateRating|offers"],
    "Event": ["name", "startDate", "location", "location.address"],
    "VideoObject": ["name", "thumbnailUrl", "uploadDate"],
}
RECOMMENDED = {
    "Organization": ["name", "url", "logo"],
    "LocalBusiness": ["telephone", "url", "openingHoursSpecification", "geo"],
    "WebSite": [],
    "BreadcrumbList": [],
    "Article": ["headline", "image", "datePublished", "dateModified",
                "author", "author.name", "author.url|author.sameAs"],
    "Product": ["image", "description"],
    "Event": ["description", "endDate", "eventStatus", "image", "location.name",
              "organizer"],
    "VideoObject": ["description", "duration", "contentUrl|embedUrl"],
}
SUBTYPES = {
    "Organization": "Corporation OnlineStore OnlineBusiness NGO EducationalOrganization "
                    "NewsMediaOrganization SportsOrganization",
    "LocalBusiness": "Restaurant CafeOrCoffeeShop Bakery BarOrPub FoodEstablishment Store "
                     "ClothingStore ElectronicsStore GroceryStore Hotel LodgingBusiness Dentist "
                     "MedicalClinic Pharmacy AutoRepair BeautySalon HairSalon HealthClub "
                     "RealEstateAgent LegalService ProfessionalService HomeAndConstructionBusiness "
                     "Plumber Electrician TravelAgency",
    "Article": "NewsArticle BlogPosting TechArticle",
    "Event": "MusicEvent SportsEvent TheaterEvent BusinessEvent EducationEvent Festival "
             "ExhibitionEvent ComedyEvent FoodEvent SocialEvent",
}
BASE_TYPE = {name: name for name in REQUIRED}
for _base, _names in SUBTYPES.items():
    BASE_TYPE.update({n: _base for n in _names.split()})

DATE_KEYS = {"datePublished", "dateModified", "uploadDate", "startDate", "endDate",
             "previousStartDate", "expires", "foundingDate", "priceValidUntil",
             "validFrom", "validThrough"}
URL_KEYS = {"url", "logo", "image", "thumbnailUrl", "contentUrl", "embedUrl", "sameAs", "item"}
NUMBER_CLAIMS = {"ratingValue", "reviewCount", "ratingCount", "price", "lowPrice", "highPrice"}
TEXT_ERRORS = {"reviewBody"}
TEXT_WARNINGS = {"streetAddress", "postalCode", "email"}
PEOPLE_KEYS = {"author", "performer"}


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.text = []
        self.blocks = []
        self._ld = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "body":  # tolerate a missing </head>
            self.stack = [s for s in self.stack if s[0] != "head"]
        if tag == "script" and (attrs.get("type") or "").split(";")[0].strip().lower() \
                == "application/ld+json":
            self._ld = []
        if tag in VOID:
            return
        style = re.sub(r"\s", "", attrs.get("style") or "").lower()
        hidden = tag in NOT_VISIBLE or "hidden" in attrs or "display:none" in style
        self.stack.append((tag, hidden))
        self.text.append(" ")

    def handle_endtag(self, tag):
        if tag == "script" and self._ld is not None:
            self.blocks.append("".join(self._ld))
            self._ld = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        self.text.append(" ")

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
        elif not any(hidden for _, hidden in self.stack):
            self.text.append(data)


def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def is_empty(value):
    return value is None or value == [] or value == {} or \
        (isinstance(value, str) and not value.strip())


def types_of(node):
    return [str(t).rsplit("/", 1)[-1] for t in as_list(node.get("@type"))]


def norm(text):
    text = str(text).replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", text).strip().casefold()


def to_decimal(text):
    try:
        number = Decimal(str(text).strip())
        return number.normalize() if number.is_finite() else None
    except InvalidOperation:
        return None


def page_numbers(text):
    """Every number on the page, read both as 1,234.56 and as 1.234,56."""
    found = set()
    for token in re.findall(r"\d[\d.,\u00a0 ]*", text):
        for part in {token, *re.split(r"[\u00a0 ]+", token)}:
            part = re.sub(r"[\u00a0 ]", "", part).strip(".,")
            for candidate in (part.replace(",", ""), part.replace(".", "").replace(",", ".")):
                number = to_decimal(candidate)
                if number is not None:
                    found.add(number)
    return found


def date_problem(value):
    if not isinstance(value, str):
        return "must be a string"
    value = value.strip()
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2})(:\d{2})?(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?", value)
    if not match:
        return "is not an ISO 8601 date"
    try:
        date.fromisoformat(match.group(1))
        if match.group(2):
            datetime.strptime(match.group(2) + (match.group(3) or ":00"), "%H:%M:%S")
    except ValueError:
        return "is not a real date or time"
    if match.group(2) and not match.group(4):
        return "timezone"
    return None


class Validator:
    def __init__(self, page_text=None):
        self.findings = []
        self.page_text = None if page_text is None else norm(page_text)
        self.numbers = page_numbers(page_text or "")
        self.digits = re.sub(r"\D", "", page_text or "")
        self.by_id = {}
        self.types = []

    def add(self, level, where, message):
        item = {"level": level, "where": where, "message": message}
        if item not in self.findings:
            self.findings.append(item)

    def resolve(self, value):
        if isinstance(value, dict) and set(value) == {"@id"}:
            return self.by_id.get(value["@id"], value)
        return value

    def has(self, node, path):
        if "|" in path:
            return any(self.has(node, p) for p in path.split("|"))
        nodes = [node]
        for key in path.split("."):
            values = []
            for item in nodes:
                item = self.resolve(item)
                if isinstance(item, dict):
                    values += [v for v in as_list(item.get(key)) if not is_empty(v)]
            nodes = values
        return bool(nodes)

    def run(self, blocks):
        roots = []
        for number, block in enumerate(blocks, 1):
            where = f"block {number}"
            if isinstance(block, str):
                try:
                    block = json.loads(block)
                except (json.JSONDecodeError, RecursionError) as exc:
                    self.add("error", where, f"invalid JSON: {exc}")
                    continue
            for item in as_list(block):
                if not isinstance(item, dict):
                    self.add("error", where, "top level must be an object")
                    continue
                context = json.dumps(item.get("@context", ""))
                if not re.search(r"https?://(www\.)?schema\.org", context):
                    self.add("error", where, "@context must be https://schema.org")
                for node in as_list(item["@graph"] if "@graph" in item else item):
                    if isinstance(node, dict):
                        roots.append((where, node))
                    else:
                        self.add("error", where, "@graph entries must be objects")
        for _, node in roots:
            self.index(node)
        for where, node in roots:
            self.check_root(where, node)
        return self.findings

    def index(self, value):
        if isinstance(value, dict):
            if isinstance(value.get("@id"), str) and len(value) > 1:
                self.by_id.setdefault(value["@id"], value)
            for child in value.values():
                self.index(child)
        elif isinstance(value, list):
            for child in value:
                self.index(child)

    def check_root(self, where, node):
        names = types_of(node)
        if not names:
            self.add("error", where, "missing @type")
        label = f"{where} {'/'.join(names) or '?'}"
        self.types += names
        bases = list(dict.fromkeys(BASE_TYPE[n] for n in names if n in BASE_TYPE))
        if names and not bases:
            self.add("info", label, "type is outside this validator's rule set; "
                                    "only generic checks were run")
        for base in bases:
            for prop in REQUIRED[base]:
                if not self.has(node, prop):
                    self.add("error", label, f"missing required property: {prop.replace('|', ' or ')}")
            for prop in RECOMMENDED[base]:
                if not self.has(node, prop):
                    self.add("info", label, f"recommended property not set: {prop.replace('|', ' or ')}")
            if base == "BreadcrumbList":
                self.check_breadcrumb(label, node)
            if base in ("Organization", "LocalBusiness") and \
                    (node.get("aggregateRating") or node.get("review")):
                self.add("warning", label, "a business marking up reviews of itself is not eligible "
                                           "for review stars")
        self.walk(label, node)
        for child in as_list(node.get("mainEntity")):
            if isinstance(child, dict) and child.get("@type"):
                self.check_root(f"{label} > mainEntity", child)

    def check_breadcrumb(self, label, node):
        items = as_list(node.get("itemListElement"))
        if len(items) < 2:
            self.add("error", label, "a breadcrumb needs at least two ListItem entries")
        for i, item in enumerate(items, 1):
            if not isinstance(item, dict):
                self.add("error", label, f"item {i} must be a ListItem object")
                continue
            if str(item.get("position")) != str(i):
                self.add("error", label, f"item {i} has position {item.get('position')!r}, expected {i}")
            if not self.has(item, "name|item.name"):
                self.add("error", label, f"item {i} has no name")
            if i < len(items) and not self.has(item, "item"):
                self.add("error", label, f"item {i} has no item URL (only the last may omit it)")

    def walk(self, where, node):
        names = types_of(node)
        if "AggregateRating" in names or "Rating" in names:
            value = to_decimal(node.get("ratingValue"))
            best = to_decimal(node.get("bestRating", 5))
            worst = to_decimal(node.get("worstRating", 1))
            if value is None:
                self.add("error", where, "ratingValue is missing or not a number")
            elif best is not None and worst is not None and not worst <= value <= best:
                self.add("error", where, f"ratingValue {value} is outside {worst} to {best}")
        if "AggregateRating" in names and not self.has(node, "ratingCount|reviewCount"):
            self.add("error", where, "AggregateRating needs ratingCount or reviewCount")
        if "Offer" in names:
            if not self.has(node, "price|priceSpecification.price"):
                self.add("error", where, "Offer needs price")
            if not self.has(node, "priceCurrency|priceSpecification.priceCurrency"):
                self.add("error", where, "Offer needs priceCurrency")
        for key, raw in node.items():
            path = f"{where} > {key}"
            for value in as_list(raw):
                if isinstance(value, dict):
                    if key in PEOPLE_KEYS:
                        self.ground_text(path, self.resolve(value).get("name"), "warning")
                    self.walk(path, value)
                elif not isinstance(value, (list, type(None))):
                    self.check_value(path, key, value)

    def check_value(self, path, key, value):
        if key in DATE_KEYS:
            problem = date_problem(value)
            if problem == "timezone":
                self.add("warning", path, f"{value!r} has a time but no timezone")
            elif problem:
                self.add("error", path, f"{value!r} {problem}")
        elif key == "duration":
            if not re.fullmatch(r"P(?=\d|T\d)(\d+D)?(T(?=\d)(\d+H)?(\d+M)?(\d+(\.\d+)?S)?)?", str(value)):
                self.add("error", path, f"{value!r} is not an ISO 8601 duration such as PT1M54S")
        elif key == "priceCurrency":
            if not re.fullmatch(r"[A-Z]{3}", str(value)):
                self.add("error", path, f"{value!r} is not a three-letter ISO 4217 code")
        elif key in URL_KEYS:
            if not re.match(r"https?://[^\s/]+", str(value)):
                self.add("error", path, f"{value!r} is not an absolute http(s) URL")
        elif key in NUMBER_CLAIMS:
            number = to_decimal(value)
            if number is None:
                self.add("error", path, f"{value!r} is not a plain number (use 1299.50, no symbols)")
            elif self.page_text is not None and number not in self.numbers:
                self.add("error", path, f"{value!r} does not appear in the visible page text")
        elif key == "telephone":
            digits = re.sub(r"\D", "", str(value))
            if self.page_text is not None and (not digits or digits[-8:] not in self.digits):
                self.add("warning", path, f"{value!r} does not appear in the visible page text")
        elif key in TEXT_ERRORS:
            self.ground_text(path, value, "error")
        elif key in TEXT_WARNINGS or key in PEOPLE_KEYS:
            self.ground_text(path, value, "warning")

    def ground_text(self, path, value, level):
        for item in as_list(value):
            if self.page_text is not None and isinstance(item, (str, int)) \
                    and norm(item) not in self.page_text:
                self.add(level, path, f"{str(item)[:80]!r} does not appear in the visible page text")


def decode(raw, charset=None):
    if not charset:
        match = re.search(rb"charset=[\"']?([\w-]+)", raw[:4096], re.I)
        charset = match.group(1).decode() if match else "utf-8"
    try:
        return raw.decode(charset, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def read_target(target):
    if re.match(r"https?://", target):
        request = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("page is larger than 10 MB")
            return decode(raw, response.headers.get_content_charset())
    return decode(Path(target).read_bytes())


def expand(target):
    if not re.match(r"https?://", target) and Path(target).is_dir():
        return sorted(str(p) for p in Path(target).rglob("*") if p.suffix.lower() in (".html", ".htm"))
    return [target]


def validate_html(html, draft=None):
    parser = PageParser()
    parser.feed(html)
    parser.close()
    validator = Validator("".join(parser.text))
    blocks = [draft] if draft is not None else parser.blocks
    if not blocks:
        validator.add("info", "page", "no JSON-LD found")
    validator.run(blocks)
    return {"types": validator.types, "findings": validator.findings}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate JSON-LD against the visible page.")
    ap.add_argument("targets", nargs="+", help="URL, HTML file, or folder")
    ap.add_argument("--jsonld", help="JSON file to validate instead of the page's own JSON-LD")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    pages = []
    for target in args.targets:
        pages += expand(target)
    if not pages:
        print("No HTML files found.", file=sys.stderr)
        return 2
    if args.jsonld and len(pages) != 1:
        ap.error("--jsonld needs exactly one page to compare with")

    results, unreadable = [], False
    for page in pages:
        try:
            draft = Path(args.jsonld).read_text(encoding="utf-8-sig") if args.jsonld else None
            results.append({"target": page, **validate_html(read_target(page), draft)})
        except (OSError, ValueError) as exc:
            unreadable = True
            results.append({"target": page, "types": [], "findings": [
                {"level": "error", "where": "page", "message": f"could not be read: {exc}"}]})

    if args.format == "json":
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        for result in results:
            print(result["target"])
            print(f"  types: {', '.join(result['types']) or 'none'}")
            for f in result["findings"]:
                print(f"  {f['level'].upper():<8}{f['where']}: {f['message']}")
        count = {level: sum(f["level"] == level for r in results for f in r["findings"])
                 for level in ("error", "warning", "info")}
        print(f"\n{count['error']} errors, {count['warning']} warnings, {count['info']} notes")
    if unreadable:
        return 2
    return int(any(f["level"] == "error" for r in results for f in r["findings"]))


if __name__ == "__main__":
    sys.exit(main())
