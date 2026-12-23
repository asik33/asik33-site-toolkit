#!/usr/bin/env python3
"""Compare an old site with its replacement and report migration problems.

Before launch (redirects are not live yet):
  compare_sites.py --phase plan --old old-sitemap.xml --new ./build --new-base https://new.example/
After launch (follows every old URL):
  compare_sites.py --phase live --old old-urls.txt --new https://new.example/ --redirects map.csv

Writes report.md, redirects.csv and 301 rules for Apache, Nginx and Cloudflare.
Sends GET requests only. Exit codes: 0 clean, 1 critical/high findings, 2 bad input.
Standard library only. Python 3.9+.
"""
import argparse
import csv
import difflib
import gzip
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

USER_AGENT = "Mozilla/5.0 (compatible; site-migration-check/0.1)"
MAX_BYTES = 20 * 1024 * 1024
MAX_HOPS = 10
LEVELS = ("critical", "high", "medium", "low", "info")
PERMANENT, TEMPORARY = {301, 308}, {302, 303, 307}


class InputError(Exception):
    pass


class HeadParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = self.h1 = self.canonical = None
        self.robots = []
        self._into = None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("title", "h1") and getattr(self, tag) is None:
            self._into = tag
            setattr(self, tag, "")
        elif tag == "meta" and a.get("name", "").lower() in ("robots", "googlebot"):
            self.robots.append(a.get("content", "").lower())
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split() \
                and self.canonical is None:
            self.canonical = a.get("href", "").strip()

    def handle_endtag(self, tag):
        if tag == self._into:
            setattr(self, tag, " ".join(getattr(self, tag).split()))
            self._into = None

    def handle_data(self, data):
        if self._into:
            setattr(self, self._into, getattr(self, self._into) + data)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    """GET without following redirects. Caches responses and pauses between requests."""

    def __init__(self, delay=0.5, timeout=20):
        self.delay, self.timeout, self.cache = delay, timeout, {}
        self.opener = urllib.request.build_opener(NoRedirect)

    def get(self, url):
        url = clean(url)
        if url not in self.cache:
            if self.cache:
                time.sleep(self.delay)
            self.cache[url] = self._fetch(url)
        return self.cache[url]

    def _fetch(self, url):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with self.opener.open(request, timeout=self.timeout) as r:
                return {"status": r.status, "headers": r.headers, "body": r.read(MAX_BYTES), "error": None}
        except urllib.error.HTTPError as exc:
            with exc:
                return {"status": exc.code, "headers": exc.headers, "body": b"", "error": None}
        except (OSError, ValueError) as exc:
            return {"status": None, "headers": {}, "body": b"", "error": str(exc) or type(exc).__name__}

    def trace(self, url):
        """Follow redirects by hand and keep every hop."""
        hops, seen, url = [], set(), clean(url)
        while True:
            if url in seen:
                return {"hops": hops, "final": url, "status": None, "problem": "loop"}
            if len(hops) > MAX_HOPS:
                return {"hops": hops, "final": url, "status": None, "problem": "too many hops"}
            seen.add(url)
            response = self.get(url)
            location = response["headers"].get("Location")
            if response["status"] in PERMANENT | TEMPORARY and location:
                hops.append((url, response["status"]))
                url = clean(urljoin(url, location))
                continue
            return {"hops": hops, "final": url, "status": response["status"], "problem": response["error"]}


def clean(url):
    """Drop the fragment, encode unsafe characters, and give bare hosts a path."""
    p = urlsplit(url.strip())
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), quote(p.path or "/", safe="/%:@!$&'()*+,;=~-._"),
                       quote(p.query, safe="=&%/:?@!$'()*+,;~-._[]"), ""))


def is_url(value):
    return bool(re.match(r"https?://", value, re.I))


def text_of(raw):
    match = re.search(rb"charset=[\"']?([\w-]+)", raw[:4096], re.I)
    try:
        return raw.decode(match.group(1).decode() if match else "utf-8", "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def head_of(raw, headers=None):
    parser = HeadParser()
    parser.feed(text_of(raw))
    robots = ",".join(parser.robots + [(headers or {}).get("X-Robots-Tag") or ""]).lower()
    return {"title": parser.title, "h1": parser.h1, "canonical": parser.canonical,
            "noindex": bool(re.search(r"\b(noindex|none)\b", robots))}


def parse_sitemap(raw):
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise InputError("sitemap contains a DTD, refusing to parse it")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise InputError(f"sitemap is not valid XML: {exc}") from None
    locs = [e.text.strip() for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "loc" and e.text
            and "image" not in e.tag and "video" not in e.tag]
    return root.tag.rsplit("}", 1)[-1] == "sitemapindex", locs


def load_urls(source, client, limit, depth=0):
    """URLs from a sitemap (URL or file, index files included) or a plain text list."""
    if is_url(source):
        trace = client.trace(source)
        if trace["status"] != 200:
            raise InputError(f"{source} returned {trace['status'] or trace['problem']}")
        raw = client.get(trace["final"])["body"]
    else:
        try:
            raw = Path(source).read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read {source}: {exc.strerror}") from None
    if raw[:2] == b"\x1f\x8b" or raw.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<"):
        is_index, urls = parse_sitemap(raw)
        if is_index:
            if depth >= 2:
                raise InputError("sitemap index is nested too deeply")
            children, urls = urls, []
            for child in children:
                if len(urls) > limit:
                    break
                urls += load_urls(child, client, limit, depth + 1)
    else:
        urls = [line.strip() for line in raw.decode("utf-8-sig", "replace").splitlines()
                if line.strip() and not line.startswith("#")]
    bad = [u for u in urls if not is_url(u)]
    if bad:
        raise InputError(f"not an absolute URL: {bad[0]}")
    return list(dict.fromkeys(clean(u) for u in urls))


def folder_pages(folder, base):
    pages = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.suffix.lower() in (".html", ".htm"):
            relative = path.relative_to(folder).as_posix()
            relative = re.sub(r"(^|/)index\.html?$", r"\1", relative)
            pages[clean(urljoin(base, quote(relative)))] = {"status": 200, **head_of(path.read_bytes())}
    return pages


def url_key(url):
    """Path in a form that ignores case, trailing slash, extension and index files."""
    p = urlsplit(url)
    path = re.sub(r"/index\.\w+$", "/", unquote(p.path).lower())
    path = re.sub(r"\.(html?|php|aspx?)$", "", path).rstrip("/")
    return path + (f"?{p.query}" if p.query else "")


def slug(url):
    return re.sub(r"[-_+\s]+", " ", url_key(url).split("?")[0].rsplit("/", 1)[-1]).strip()


def best(value, candidates):
    """Closest candidate as (url, score, lead over the runner-up)."""
    scored = sorted(((difflib.SequenceMatcher(None, value, text, autojunk=False).ratio(), url)
                     for url, text in candidates if text), reverse=True)[:2]
    if not scored:
        return None, 0.0, 0.0
    return scored[0][1], scored[0][0], scored[0][0] - (scored[1][0] if len(scored) > 1 else 0)


def match_url(old, new_pages, old_title=None):
    """Return (new_url, method, score, status). Only an identical path is accepted unreviewed."""
    key = url_key(old)
    same = [u for u in new_pages if url_key(u) == key]
    if same:
        return same[0], "path", 1.0, "ok" if len(same) == 1 else "needs review"
    name = slug(old)
    if name:
        url, score, lead = best(name, [(u, slug(u)) for u in new_pages])
        if score >= 0.95 and lead >= 0.05:
            return url, "slug", score, "ok" if score == 1 else "needs review"
        if score >= 0.75:
            return url, "slug", score, "needs review"
    if old_title:
        url, score, _ = best(old_title.lower(), [(u, (p.get("title") or "").lower())
                                                 for u, p in new_pages.items()])
        if score >= 0.75:
            return url, "title", score, "needs review"
    return None, "none", 0.0, "unmatched"


def robots_blocks(robots, url):
    """Longest-match robots.txt evaluation for Googlebot, with * and $ support."""
    groups, agents, in_rules = {}, [], False
    for line in robots.splitlines():
        field, _, value = line.split("#")[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif field in ("allow", "disallow"):
            in_rules = True
            for agent in agents:
                if value:
                    groups[agent].append((field == "allow", value))
    p = urlsplit(url)
    path = p.path + (f"?{p.query}" if p.query else "")
    winner = (-1, True)
    for allow, rule in groups.get("googlebot", groups.get("*", [])):
        end = rule.endswith("$")
        pattern = ".*".join(re.escape(part) for part in rule.rstrip("$").split("*"))
        if re.match(pattern + ("$" if end else ""), path):
            winner = max(winner, (len(rule), allow))
    return not winner[1]


def is_home(url):
    return url_key(url) == ""


class Report:
    def __init__(self):
        self.items, self.notes = [], []

    def add(self, level, check, url, detail):
        item = (level, check, url, detail)
        if item not in self.items:
            self.items.append(item)

    def count(self, level):
        return sum(i[0] == level for i in self.items)


def check_live(old, trace, new_hosts, report, planned):
    hops, final, status = trace["hops"], trace["final"], trace["status"]
    if trace["problem"] in ("loop", "too many hops"):
        report.add("critical", "redirect loop", old, f"{trace['problem']} at {final}")
        return False
    if status is None:
        report.add("high", "unreachable", old, trace["problem"])
        return False
    if status == 410:
        report.add("info", "removed", old, "returns 410; confirm the removal is intended")
        return False
    if status != 200:
        report.add("high", "lost URL", old, f"ends at HTTP {status}" + (f" ({final})" if hops else ""))
        return False
    temporary = [code for _, code in hops if code in TEMPORARY]
    if temporary:
        report.add("medium", "temporary redirect", old, f"uses {temporary[0]}; use 301 or 308 for a permanent move")
    if len(hops) > 1:
        report.add("medium" if len(hops) > 3 else "low", "redirect chain", old,
                   f"{len(hops)} hops before {final}; redirect to it directly")
    if urlsplit(final).netloc not in new_hosts:
        text = "still answers 200 on the old host" if not hops else f"ends on another host: {final}"
        report.add("high", "not redirected", old, text)
        return False
    if is_home(final) and not is_home(old):
        report.add("high", "redirected to homepage", old, "send it to the closest matching page, or return 404/410")
        return False
    if planned and clean(planned) != final:
        report.add("medium", "differs from redirect map", old, f"expected {planned}, got {final}")
    return True


def check_page(url, page, old_hosts, new_hosts, robots, report):
    if page["status"] != 200:
        report.add("medium", "sitemap URL not 200", url, f"HTTP {page['status'] or page.get('error')}")
        return
    if page["noindex"]:
        report.add("high", "noindex", url, "the new page asks search engines not to index it")
    if robots and robots_blocks(robots, url):
        report.add("high", "blocked by robots.txt", url, "Googlebot may not crawl this page")
    if not page["canonical"]:
        report.add("low", "no canonical", url, "add a self-referencing canonical")
    else:
        target = clean(urljoin(url, page["canonical"]))
        if urlsplit(target).netloc in old_hosts - new_hosts:
            report.add("high", "canonical to old host", url, target)
        elif target != url:
            report.add("medium", "canonical to another URL", url, target)


def check_text(old_url, old, new_url, new, report):
    for field in ("title", "h1"):
        before, after = old.get(field) or "", new.get(field) or ""
        if before and before != after:
            report.add("low" if after else "medium", f"{field} changed", new_url,
                       f"was {before!r}, now {after!r}" if after else f"was {before!r}, now empty")


def write_rules(rows, out):
    """301 rules for rows marked ok. Returns the sources that need manual rules."""
    apache = ["RewriteEngine On"]
    nginx, cloudflare, skipped = [], [], []
    for row in rows:
        old, new = row["old_url"], row["new_url"]
        if row["status"] != "ok" or old == new:
            continue
        p = urlsplit(old)
        path = unquote(p.path)
        if re.search(r"[\x00-\x1f\x7f\"\\]", path) or "\ufffd" in path:
            skipped.append(old)
            continue
        condition = f"RewriteCond %{{QUERY_STRING}} \"^{re.escape(p.query)}$\"" if p.query else None
        if condition:
            apache.append(condition)
        safe = new.replace("%", r"\%").replace("$", r"\$")
        apache.append(f"RewriteRule \"^/?{re.escape(path.lstrip('/'))}$\" \"{safe}\" [R=301,L,NE"
                      + (",QSD]" if p.query else "]"))
        if p.query:
            skipped.append(old)
            continue
        nginx.append(f'location = "{path}" {{ return 301 "{new.replace("$", "%24")}"; }}')
        cloudflare.append([old, new, 301])
    (out / "redirects-apache.htaccess").write_text("\n".join(apache) + "\n", encoding="utf-8")
    (out / "redirects-nginx.conf").write_text("\n".join(nginx) + "\n", encoding="utf-8")
    with open(out / "redirects-cloudflare.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(cloudflare)
    return skipped


def cell(value):
    return re.sub(r"\s+", " ", str(value)).replace("|", "\\|")


def write_report(path, args, report, rows, new_count, skipped):
    tally = {s: sum(r["status"] == s for r in rows) for s in ("ok", "needs review", "unmatched")}
    lines = ["# Site migration report", "",
             f"- Phase: {args.phase}", f"- Old URLs checked: {len(rows)}", f"- New pages checked: {new_count}",
             f"- Mapping: {tally['ok']} ok, {tally['needs review']} needs review, {tally['unmatched']} unmatched",
             "- Findings: " + ", ".join(f"{report.count(lv)} {lv}" for lv in LEVELS)]
    lines += [f"- Note: {note}" for note in report.notes]
    for level in LEVELS:
        items = [i for i in report.items if i[0] == level]
        if items:
            lines += ["", f"## {level.capitalize()}", "", "| Check | URL | Detail |", "|---|---|---|"]
            lines += [f"| {cell(c)} | {cell(u)} | {cell(d)} |" for _, c, u, d in items]
    open_rows = [r for r in rows if r["status"] != "ok"]
    if open_rows:
        lines += ["", "## Mapping to decide", "", "| Old URL | Suggested URL | Based on | Score |", "|---|---|---|---|"]
        lines += [f"| {cell(r['old_url'])} | {cell(r['new_url'] or 'none')} | {r['method']} | {r['score']} |"
                  for r in open_rows]
    if skipped:
        lines += ["", "## Redirects to write by hand", "",
                  "These sources have a query string or unusual characters. Query strings are covered by the "
                  "Apache rules only.", ""] + [f"- {u}" for u in skipped]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_map(path):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [r for r in csv.reader(f) if len(r) >= 2 and is_url(r[0]) and is_url(r[1])]
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror}") from None
    if not rows:
        raise InputError(f"{path} has no rows of the form old_url,new_url")
    return {clean(r[0]): clean(r[1]) for r in rows}


def run(args):
    client, report = Client(args.delay), Report()
    old_urls = load_urls(args.old, client, args.limit)
    if not old_urls:
        raise InputError("the old URL list is empty")
    if len(old_urls) > args.limit:
        report.notes.append(f"only the first {args.limit} of {len(old_urls)} old URLs were checked (--limit)")
        old_urls = old_urls[:args.limit]
    planned = read_map(args.redirects) if args.redirects else {}
    old_hosts = {urlsplit(u).netloc for u in old_urls}

    robots = ""
    if is_url(args.new):
        base = clean(args.new)
        sitemap = args.new_sitemap or urljoin(base, "/sitemap.xml")
        new_urls = load_urls(sitemap, client, args.limit)
        if len(new_urls) > args.limit:
            report.notes.append(f"only the first {args.limit} of {len(new_urls)} new URLs were checked (--limit)")
            new_urls = new_urls[:args.limit]
        new_pages = {}
        for url in new_urls:
            r = client.get(url)
            new_pages[url] = {"status": r["status"], "error": r["error"], **head_of(r["body"], r["headers"])}
        r = client.get(urljoin(base, "/robots.txt"))
        if r["status"] == 200:
            robots = text_of(r["body"])
        elif r["status"] is None or r["status"] >= 500:
            report.add("high", "robots.txt unavailable", urljoin(base, "/robots.txt"),
                       f"{r['status'] or r['error']}; return the file, or a 404 if there is none")
    else:
        if not Path(args.new).is_dir():
            raise InputError(f"{args.new} is not a URL or a folder")
        if args.phase == "live":
            raise InputError("--phase live needs --new to be a URL")
        if not args.new_base:
            raise InputError("a local --new folder needs --new-base, for example https://new.example/")
        base = clean(args.new_base)
        new_pages = folder_pages(args.new, base)
        robots_file = Path(args.new) / "robots.txt"
        if robots_file.is_file():
            robots = robots_file.read_text(encoding="utf-8", errors="replace")
    new_hosts = {urlsplit(base).netloc} | {urlsplit(u).netloc for u in new_pages}
    for url, page in new_pages.items():
        check_page(url, page, old_hosts, new_hosts, robots, report)

    snapshot = {}
    if args.old_snapshot:
        if not Path(args.old_snapshot).is_dir():
            raise InputError(f"{args.old_snapshot} is not a folder")
        snapshot = {url_key(u): p for u, p in folder_pages(
            args.old_snapshot, urljoin(old_urls[0], "/")).items()}
    else:
        report.notes.append("title and H1 comparison was not run (no --old-snapshot folder)")

    usable = {u: p for u, p in new_pages.items() if p["status"] == 200}
    rows = []
    for old in old_urls:
        before = snapshot.get(url_key(old), {})
        target = None
        if args.phase == "live":
            trace = client.trace(old)
            if check_live(old, trace, new_hosts, report, planned.get(old)):
                target = (trace["final"], "live", 1.0, "ok")
        if target is None and old in planned:
            target = (planned[old], "map", 1.0, "ok")
            if new_pages and planned[old] not in usable:
                report.add("medium", "map target not in new site", old, planned[old])
        if target is None:
            target = match_url(old, usable, before.get("title"))
            if args.phase == "plan" and target[3] == "unmatched":
                report.add("high", "no equivalent page", old, "choose a target, or plan a 404/410")
        url, method, score, status = target
        rows.append({"old_url": old, "new_url": url or "", "method": method,
                     "score": f"{score:.2f}", "status": status})
        if status == "ok" and before and url in new_pages:
            check_text(old, before, url, new_pages[url], report)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "redirects.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, ["old_url", "new_url", "method", "score", "status"])
        writer.writeheader()
        writer.writerows(rows)
    skipped = write_rules(rows, out)
    write_report(out / "report.md", args, report, rows, len(new_pages), skipped)
    print(f"{len(rows)} old URLs, {len(new_pages)} new pages: "
          + ", ".join(f"{report.count(lv)} {lv}" for lv in LEVELS))
    print(f"Report: {out / 'report.md'}")
    return int(bool(report.count("critical") or report.count("high")))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare an old site with its replacement.")
    ap.add_argument("--phase", choices=("plan", "live"), required=True,
                    help="plan: before launch; live: follow redirects from the old URLs")
    ap.add_argument("--old", required=True, help="old sitemap (URL or file) or text file with one URL per line")
    ap.add_argument("--new", required=True, help="new site URL, or build folder with --phase plan")
    ap.add_argument("--new-base", help="public base URL of a local --new folder")
    ap.add_argument("--new-sitemap", help="new sitemap, default <new>/sitemap.xml")
    ap.add_argument("--old-snapshot", help="folder with saved HTML of the old site, for title and H1 checks")
    ap.add_argument("--redirects", help="existing redirect map: CSV with old_url,new_url")
    ap.add_argument("--out", default="migration-report", help="output folder")
    ap.add_argument("--limit", type=int, default=500, help="maximum URLs per site")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between requests")
    args = ap.parse_args(argv)
    try:
        return run(args)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
