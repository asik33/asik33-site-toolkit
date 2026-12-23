import contextlib
import csv
import io
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import compare_sites as c  # noqa: E402


def page(title="T", canonical="", extra=""):
    link = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    return 200, {}, f"<html><head><title>{title}</title>{link}{extra}</head><body><h1>{title}</h1></body></html>"


def start(routes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = routes.get(self.path, (404, {}, ""))
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            body = body.encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def sitemap(urls):
    return "<?xml version='1.0'?><urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>" + \
        "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>"


def call(*argv):
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        return c.main(list(argv)), err.getvalue()


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        old_routes, new_routes = {}, {}
        cls.old_server, old = start(old_routes)
        cls.new_server, new = start(new_routes)
        cls.old, cls.new = old, new

        def to(url, code=301):
            return code, {"Location": url}, ""
        old_routes.update({
            "/": to(f"{new}/"), "/good": to(f"{new}/good"), "/temp": to(f"{new}/good", 302),
            "/chain": to("/chain2"), "/chain2": to(f"{new}/good"),
            "/loop": to("/loop2"), "/loop2": to("/loop"),
            "/dumped": to(f"{new}/"), "/still": page("Still here"), "/gone": (410, {}, ""),
            "/wrong": to(f"{new}/good")})
        new_routes.update({
            "/": page("Home", f"{new}/"), "/good": page("Good", f"{new}/good"),
            "/oldcanon": page("C", f"{old}/oldcanon"), "/hidden": page("N", f"{new}/hidden",
                                                                      '<meta name="robots" content="noindex">'),
            "/private/x": page("P", f"{new}/private/x"),
            "/header": (200, {"X-Robots-Tag": "noindex"}, "<title>H</title>"),
            "/robots.txt": (200, {}, "User-agent: *\nDisallow: /private/\n"),
            "/sitemap.xml": (200, {}, sitemap([f"{new}{p}" for p in (
                "/", "/good", "/oldcanon", "/hidden", "/private/x", "/header", "/broken")]))})
        paths = ["/", "/good", "/temp", "/chain", "/loop", "/dumped", "/still", "/gone", "/lost", "/wrong"]
        (tmp / "old.txt").write_text("\n".join(old + p for p in paths), encoding="utf-8")
        (tmp / "map.csv").write_text(f"old_url,new_url\n{old}/wrong,{new}/oldcanon\n", encoding="utf-8")
        cls.code, cls.err = call("--phase", "live", "--old", str(tmp / "old.txt"), "--new", new,
                                 "--redirects", str(tmp / "map.csv"), "--out", str(tmp / "out"), "--delay", "0")
        cls.report = (tmp / "out/report.md").read_text(encoding="utf-8")
        with open(tmp / "out/redirects.csv", encoding="utf-8") as f:
            cls.rows = {r["old_url"]: r for r in csv.DictReader(f)}

    @classmethod
    def tearDownClass(cls):
        for server in (cls.old_server, cls.new_server):
            server.shutdown()
            server.server_close()
        cls.tmp.cleanup()

    def assertFinding(self, check, url):
        self.assertIn(f"| {check} | {url} |", self.report)

    def test_exit_code(self):
        self.assertEqual((self.code, self.err), (1, ""))

    def test_redirect_findings(self):
        for check, path in (("temporary redirect", "/temp"), ("redirect chain", "/chain"),
                            ("redirect loop", "/loop"), ("redirected to homepage", "/dumped"),
                            ("not redirected", "/still"), ("removed", "/gone"), ("lost URL", "/lost"),
                            ("differs from redirect map", "/wrong")):
            self.assertFinding(check, self.old + path)

    def test_new_page_findings(self):
        for check, path in (("canonical to old host", "/oldcanon"), ("noindex", "/hidden"),
                            ("noindex", "/header"), ("blocked by robots.txt", "/private/x"),
                            ("sitemap URL not 200", "/broken"), ("no canonical", "/header")):
            self.assertFinding(check, self.new + path)

    def test_good_redirect_is_quiet(self):
        self.assertNotIn(f"| {self.old}/good |", self.report)
        self.assertNotIn(f"| {self.old}/ |", self.report)
        self.assertEqual(self.rows[f"{self.old}/good"]["status"], "ok")

    def test_skipped_check_is_disclosed(self):
        self.assertIn("title and H1 comparison was not run", self.report)


class Plan(unittest.TestCase):
    def test_folder_plan(self):
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            for file, title in (("new/index.html", "Home"), ("new/about/index.html", "About the team"),
                                ("new/guides/espresso-grinder.html", "Grinders"),
                                ("new/plans.html", "Pricing for small teams"),
                                ("old/about.html", "About us"), ("old/p7.html", "Pricing for small teams")):
                (tmp / file).parent.mkdir(parents=True, exist_ok=True)
                (tmp / file).write_text(page(title)[2], encoding="utf-8")
            old = "https://old.example"
            (tmp / "old.txt").write_text("\n".join(old + p for p in (
                "/", "/about.html", "/blog/espresso-grinder", "/blog/espresso-grinders-2", "/p7.html",
                "/zzz", "/blog/espresso-grinder?ref=a")), encoding="utf-8")
            code, err = call("--phase", "plan", "--old", str(tmp / "old.txt"), "--new", str(tmp / "new"),
                             "--new-base", "https://new.example/", "--old-snapshot", str(tmp / "old"),
                             "--out", str(tmp / "out"))
            self.assertEqual((code, err), (1, ""))
            with open(tmp / "out/redirects.csv", encoding="utf-8") as f:
                rows = {r["old_url"][len(old):]: (r["new_url"], r["method"], r["status"]) for r in csv.DictReader(f)}
            new = "https://new.example"
            self.assertEqual(rows["/"], (f"{new}/", "path", "ok"))
            self.assertEqual(rows["/about.html"], (f"{new}/about/", "path", "ok"))
            self.assertEqual(rows["/blog/espresso-grinder"], (f"{new}/guides/espresso-grinder.html", "slug", "ok"))
            self.assertEqual(rows["/blog/espresso-grinders-2"][2], "needs review")
            self.assertEqual(rows["/p7.html"], (f"{new}/plans.html", "title", "needs review"))
            self.assertEqual(rows["/zzz"], ("", "none", "unmatched"))
            report = (tmp / "out/report.md").read_text(encoding="utf-8")
            self.assertIn("was 'About us', now 'About the team'", report)
            apache = (tmp / "out/redirects-apache.htaccess").read_text(encoding="utf-8")
            self.assertIn(r'RewriteRule "^/?about\.html$" "https://new.example/about/" [R=301,L,NE]', apache)
            self.assertIn("RewriteCond", apache)
            nginx = (tmp / "out/redirects-nginx.conf").read_text(encoding="utf-8")
            self.assertIn('location = "/about.html" { return 301 "https://new.example/about/"; }', nginx)
            self.assertNotIn("grinders-2", nginx)  # unreviewed rows never become rules

    def test_bad_input(self):
        code, err = call("--phase", "plan", "--old", "absent.txt", "--new", ".", "--new-base", "https://new.example/")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)


class Units(unittest.TestCase):
    def test_robots(self):
        text = "User-agent: *\nDisallow: /\n\nUser-agent: Googlebot\nDisallow: /a\nAllow: /a/b\nDisallow: /*.pdf$"
        for path, blocked in (("/", False), ("/a/x", True), ("/a/b/c", False), ("/f.pdf", True), ("/f.pdfx", False)):
            self.assertEqual(c.robots_blocks(text, "https://new.example" + path), blocked, path)

    def test_sitemap_index_and_dtd(self):
        self.assertEqual(c.parse_sitemap(b"<sitemapindex><sitemap><loc>https://a.example/1.xml</loc></sitemap>"
                                         b"</sitemapindex>"), (True, ["https://a.example/1.xml"]))
        with self.assertRaises(c.InputError):
            c.parse_sitemap(b"<!DOCTYPE x [<!ENTITY a 'b'>]><urlset/>")

    def test_image_locs_are_ignored(self):
        xml = (b"<urlset xmlns:image='http://www.google.com/schemas/sitemap-image/1.1'><url>"
               b"<loc>https://a.example/</loc><image:image><image:loc>https://a.example/i.jpg</image:loc>"
               b"</image:image></url></urlset>")
        self.assertEqual(c.parse_sitemap(xml)[1], ["https://a.example/"])

    def test_control_characters_never_reach_rules(self):
        with tempfile.TemporaryDirectory() as name:
            rows = [{"old_url": "https://old.example/a%0Aevil", "new_url": "https://new.example/", "status": "ok"}]
            self.assertEqual(c.write_rules(rows, Path(name)), ["https://old.example/a%0Aevil"])
            self.assertNotIn("evil", (Path(name) / "redirects-nginx.conf").read_text())


if __name__ == "__main__":
    unittest.main()
