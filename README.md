# ASIK33 Site Toolkit

ASIK33 Site Toolkit is a set of [Claude Code](https://claude.com/claude-code) skills for two jobs that are easy to get wrong: writing honest structured data, and moving a website without losing its pages.

| Skill | What it does |
|---|---|
| [`schema-builder`](schema-builder/SKILL.md) | Writes JSON-LD from what a page really says, and checks every claim against the visible text |
| [`site-migration-check`](site-migration-check/SKILL.md) | Compares old and new sites, finds broken moves, and prepares 301 redirects |

The scripts use only the Python standard library (3.9 or newer). There is nothing else to install.

## Install

In Claude Code:

```
/plugin marketplace add GITHUB_OWNER/asik33-site-toolkit
/plugin install asik33-site-toolkit@asik33-site-toolkit
```

To try a local copy, use its folder path in the first command.

## Use

Ask in plain language:

- "Create schema markup for https://example.com/products/oak-lamp"
- "Check the JSON-LD in this folder and tell me what is wrong"
- "We are moving from old.example to new.example next week. Build the redirect map."
- "We launched yesterday. Did we lose any URLs?"

The scripts also work without Claude:

```bash
python schema-builder/scripts/validate_jsonld.py page.html
python site-migration-check/scripts/compare_sites.py --help
```

## Example

The validator on [a page whose markup claims a rating readers cannot see](schema-builder/tests/fixtures/product-bad.html), shortened:

```
types: Product
ERROR   block 1 Product > aggregateRating > ratingValue: '4.9' does not appear in the visible page text
ERROR   block 1 Product > aggregateRating > reviewCount: '3120' does not appear in the visible page text
ERROR   block 1 Product > offers > price: '$24' is not a plain number (use 1299.50, no symbols)
ERROR   block 1 Product > offers > priceCurrency: 'usd' is not a three-letter ISO 4217 code
```

## Principles

- **No invented facts.** Ratings, prices, addresses and authors come from the page or stay out.
- **Guesses are labelled.** Uncertain redirect matches are marked "needs review" and never become rules on their own.
- **You stay in control.** The skills prepare files. They do not change your server.

## Limits

- JavaScript is not executed. Save the rendered HTML first for client-rendered pages.
- Valid markup makes a page eligible for rich results. It does not guarantee them.
- The migration check cannot see rankings or traffic.

## Tests

```bash
python -m unittest discover -s schema-builder/tests
python -m unittest discover -s site-migration-check/tests
```

## About

Maintained by ASIK33. Bug reports and pull requests are welcome; please include a small HTML sample that shows the problem.

Released under the [MIT License](LICENSE).
