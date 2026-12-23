# Type reference

Checked against Google Search Central in December 2026. Requirements change, so open the linked page when a decision depends on one.

| Type | Use for | Required | Worth adding when the page shows it |
|---|---|---|---|
| [Organization](https://developers.google.com/search/docs/appearance/structured-data/organization) | Home or about page | none | `name`, `url`, `logo` (at least 112x112 px), `sameAs`, `contactPoint`, `address` |
| [LocalBusiness](https://developers.google.com/search/docs/appearance/structured-data/local-business) | A place customers visit | `name`, `address` | `telephone`, `url`, `openingHoursSpecification`, `geo`, `priceRange` |
| [WebSite](https://developers.google.com/search/docs/appearance/site-names) | Home page only, for the site name | `name`, `url` | `alternateName` |
| [BreadcrumbList](https://developers.google.com/search/docs/appearance/structured-data/breadcrumb) | Pages with a breadcrumb | `itemListElement` with two or more ListItems, each with `position`, `name`, `item` | The last ListItem may omit `item` |
| [Article](https://developers.google.com/search/docs/appearance/structured-data/article) | News, blog posts | none | `headline`, `image`, `datePublished`, `dateModified`, `author.name`, `author.url` |
| [Product](https://developers.google.com/search/docs/appearance/structured-data/product-snippet) | One product | `name`, and one of `review`, `aggregateRating`, `offers` | `image`, `description`, `sku`, `brand.name` |
| [Event](https://developers.google.com/search/docs/appearance/structured-data/event) | One dated event | `name`, `startDate`, `location`, `location.address` | `endDate`, `eventStatus`, `image`, `offers`, `organizer`, `performer` |
| [VideoObject](https://developers.google.com/search/docs/appearance/structured-data/video) | A page with a video | `name`, `thumbnailUrl`, `uploadDate` | `description`, `duration`, `contentUrl` or `embedUrl` |

If a page sells the product directly, the [merchant listing](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing) rules also apply: `name`, `image` and `offers`, with a price above zero and a currency.

## Formats

- Dates: `2026-05-20` or `2026-05-20T09:00:00+07:00`. Include the UTC offset whenever there is a time.
- Event with an unknown start time: use the date alone, not midnight.
- Duration: `PT1M54S`.
- Price: `1299.50`, with the currency in `priceCurrency`.
- Opening hours: `09:00` in `opens` and `closes`.

## Policy

From the [structured data guidelines](https://developers.google.com/search/docs/appearance/structured-data/sd-policies) and the [review guidelines](https://developers.google.com/search/docs/appearance/structured-data/review-snippet):

- Do not mark up content that readers cannot see on the page.
- Do not mark up fake or misleading content, including fake reviews.
- Ratings must come directly from users, and must not be aggregated from other websites.
- LocalBusiness and Organization pages are not eligible for stars on reviews of themselves.
- Pages with structured data must not be blocked by robots.txt or `noindex`.
