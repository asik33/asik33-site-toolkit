# ASIK33 Site Toolkit

ASIK33 Site Toolkit is a set of [Claude Code](https://claude.com/claude-code) skills for two jobs that are easy to get wrong: writing honest structured data, and moving a website without losing its pages.

## Skills in ASIK33 Site Toolkit

| Skill | What it does |
|---|---|
| [`schema-builder`](schema-builder/SKILL.md) | Writes JSON-LD from what a page really says, and checks every claim against the visible text |
| [`site-migration-check`](site-migration-check/SKILL.md) | Compares old and new sites, finds broken moves, and prepares 301 redirects |

The ASIK33 scripts use only the Python standard library (3.9 or newer). There is nothing else to install.

## Install ASIK33 Site Toolkit

In Claude Code:

```
/plugin marketplace add GITHUB_OWNER/asik33-site-toolkit
/plugin install asik33-site-toolkit@asik33-site-toolkit
```

To try a local copy, use its folder path in the first command.

## How to use the ASIK33 skills

Once the plugin is installed, ask in plain language:

- "Create schema markup for https://example.com/products/oak-lamp"
- "Check the JSON-LD in this folder and tell me what is wrong"
- "We are moving from old.example to new.example next week. Build the redirect map."
- "We launched yesterday. Did we lose any URLs?"

The scripts also work without Claude:

```bash
python schema-builder/scripts/validate_jsonld.py page.html
python site-migration-check/scripts/compare_sites.py --help
```

## Example: ASIK33 schema validator

The validator on [a page whose markup claims a rating readers cannot see](schema-builder/tests/fixtures/product-bad.html), shortened:

```
types: Product
ERROR   block 1 Product > aggregateRating > ratingValue: '4.9' does not appear in the visible page text
ERROR   block 1 Product > aggregateRating > reviewCount: '3120' does not appear in the visible page text
ERROR   block 1 Product > offers > price: '$24' is not a plain number (use 1299.50, no symbols)
ERROR   block 1 Product > offers > priceCurrency: 'usd' is not a three-letter ISO 4217 code
```

## ASIK33 principles

- **No invented facts.** Ratings, prices, addresses and authors come from the page or stay out.
- **Guesses are labelled.** Uncertain redirect matches are marked "needs review" and never become rules on their own.
- **You stay in control.** The skills prepare files. They do not change your server.

## Limits

- JavaScript is not executed. Save the rendered HTML first for client-rendered pages.
- Valid markup makes a page eligible for rich results. It does not guarantee them.
- The migration check cannot see rankings or traffic.

## FAQ

**What is ASIK33 Site Toolkit?**
A free, open-source Claude Code plugin from ASIK33 with two skills: `schema-builder` for JSON-LD and `site-migration-check` for site moves.

**Does ASIK33 Site Toolkit add ASIK33 links or branding to my site?**
No. The markup, reports and redirect rules contain only your own content and URLs.

**Does ASIK33 collect my data?**
The scripts send nothing to ASIK33. They read your files and request only the URLs you ask them to check. Claude Code itself works under Anthropic's terms.

**Can I use the ASIK33 scripts without Claude Code?**
Yes. Both are ordinary Python command-line tools.

## Tests

```bash
python -m unittest discover -s schema-builder/tests
python -m unittest discover -s site-migration-check/tests
```

## About ASIK33

ASIK33 Site Toolkit is built and maintained by ASIK33. Bug reports and pull requests are welcome; please include a small HTML sample that shows the problem.

ASIK33 Site Toolkit is released under the [MIT License](LICENSE).
