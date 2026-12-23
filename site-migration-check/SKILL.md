---
name: site-migration-check
description: Check a website migration before or after launch and build a 301 redirect map. Use when the user is changing domain, CMS, URL structure or moving to HTTPS, asks for a redirect map, or lost traffic after a redesign. Finds lost URLs, redirect chains and loops, temporary redirects, redirects dumped on the homepage, wrong canonicals, leftover noindex, robots.txt blocks and changed titles.
---

# Site Migration Check

Compare the old URLs with the new site, report what would lose visitors, and prepare redirects for the user to install.

## Ask first, if not already clear

- Has the new site launched? Not yet means `plan`; launched means `live`.
- Where is the full list of old URLs? A sitemap is a start, but exports from analytics, Search Console or server logs catch pages that sitemaps miss.
- Is there a saved copy of the old HTML? It is needed to compare titles and H1s.
- Which server handles redirects: Apache, Nginx or Cloudflare?

Only check sites the user owns or is working on.

## Run

Before launch, against a build folder or a staging URL:

```bash
python "${CLAUDE_SKILL_DIR}/scripts/compare_sites.py" --phase plan --old old-sitemap.xml \
  --new ./build --new-base https://new.example/ --old-snapshot ./old-html
```

After launch:

```bash
python "${CLAUDE_SKILL_DIR}/scripts/compare_sites.py" --phase live --old old-urls.txt \
  --new https://new.example/ --redirects redirects.csv
```

The script sends GET requests only, waits 0.5 seconds between them, and stops at 500 URLs per site. Raise `--limit` only with the user's agreement. Report every "Note" line the script prints in the report, since those are checks that did not run.

## Workflow

1. Run the script and read `report.md`.
2. **Resolve the mapping.** Rows marked `needs review` are guesses. Open both pages and accept a match only if the new page answers the same need. For `unmatched` rows, suggest a target with a reason, or a 404/410 if the content is really gone. Ask the user about pages that matter.
3. Save the decisions as a CSV with `old_url,new_url` and rerun with `--redirects`. Rules are written only for `ok` rows.
4. Explain findings in order of severity, using [references/checks.md](references/checks.md) for fixes. Group findings that share one cause, such as a template with the wrong canonical.
5. Hand over the redirect file for their server. After they install it, run `--phase live` to confirm.

Never send unmatched pages to the homepage to make the numbers look better.

**Do not install redirects, change DNS or edit server configuration** unless the user explicitly asks. A wrong rule can take a site offline.

## Files produced

| File | Contents |
|---|---|
| `report.md` | Findings by severity and mappings to decide |
| `redirects.csv` | `old_url,new_url,method,score,status` |
| `redirects-apache.htaccess` | mod_rewrite rules |
| `redirects-nginx.conf` | `location` blocks for the old server block |
| `redirects-cloudflare.csv` | Bulk Redirects import |

## Limits

The script does not run JavaScript or follow meta refresh redirects. It checks pages listed in the new sitemap, so pages missing from it are not inspected. It cannot see rankings or traffic; do not promise recovery.
