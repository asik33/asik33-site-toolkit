# Checks and fixes

Based on Google's guides to [site moves](https://developers.google.com/search/docs/crawling-indexing/site-move-with-url-changes) and [redirects](https://developers.google.com/search/docs/crawling-indexing/301-redirects), read in December 2026.

| Level | Check | Fix |
|---|---|---|
| Critical | redirect loop | Two rules point at each other. Look for HTTPS, `www` or trailing-slash rules that clash with the new map. |
| High | lost URL | Redirect to the closest equivalent. If nothing replaces it, a 404 or 410 is correct. |
| High | not redirected | The old host still serves the page. Add the redirect, or check that DNS and the CDN point to the server holding the rules. |
| High | redirected to homepage | Choose a relevant page. Many old URLs sent to one irrelevant page can be treated as soft 404s. |
| High | canonical to old host | Replace the hard-coded domain in the template or CMS setting. |
| High | noindex | Remove the staging `noindex` from the meta tag or the `X-Robots-Tag` header. |
| High | blocked by robots.txt | Remove staging rules such as `Disallow: /`. |
| High | robots.txt unavailable | Return the file, or a real 404 if there is none. |
| High | no equivalent page | Plan phase only. Pick a target or accept the loss knowingly. |
| High | unreachable | Check DNS, the certificate and the firewall, then rerun. |
| Medium | temporary redirect | Change 302, 303 or 307 to 301 or 308 if the move is permanent. |
| Medium | differs from redirect map | An older or broader rule probably matches first. Move specific rules above general ones. |
| Medium | map target not in new site | The target is missing from the new sitemap or build, or is misspelled. |
| Medium | sitemap URL not 200 | List only final, working URLs in the sitemap. |
| Medium | canonical to another URL | Fine for deliberate duplicates. Otherwise make it self-referencing. |
| Medium or low | title or H1 changed | Confirm the change was intended. Restore the old text if the page's topic did not change. |
| Low, medium above 3 hops | redirect chain | Point the first URL at the final one. Google suggests no more than 3 hops, and fewer than 5. |
| Low | no canonical | Add a self-referencing canonical. |
| Info | removed | A 410 is a valid answer. Confirm it was intended. |

## After launch

- Keep the redirects for as long as possible, at least one year.
- Submit the new sitemap, and use Search Console's Change of Address tool if the domain changed.
- Update internal links, hreflang and structured data to the new URLs instead of relying on redirects.
- Rerun the live check after a day and again after a week.
