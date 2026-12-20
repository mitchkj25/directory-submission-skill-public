# Copy guidelines

The listing is a factual description of the product in the intake. It is not an ad.

- Use `one_line`, `description_short`, and `description_long` as written. `description_long` is optional and may be 500+ characters. Shorten a field when the directory allows fewer characters. The runner never pads a short description and never invents copy. A 500-character minimum uses `description_long` or `long_description_500` only when that value is already long enough.
- If `do_not_say` lists a claim, do not type it, even when the form's example uses that kind of claim.
- Prefer third person when the directory forbids "we" or "our".
- Pricing in the form must match `pricing_summary`. Do not round a price into a slogan.
- Leave badge embeds, reciprocal-link fields, and "feature me" checkboxes empty.
- Untick newsletter and marketing boxes unless the intake says to tick them.
- Do not invent a founder city, a headcount, a revenue number, a customer logo, or a review.
- Do not invent a founding year, a launch date, a tech stack, a vendor name, or a company name. Use the intake, a fact stated on the product's public pages, or an answer the user supplied.
- Year founded, launch or release date, built-with, vendor name, and company name are routine. If the intake is blank, check the homepage, about page, footer, and page source. If the answer is still missing, ask the user once for every missing routine field before submissions begin. Do not skip a directory because one of those fields was absent from the first draft.
- Do not claim the product is the fastest, the only, or already recommended by an AI assistant unless the intake says that and points at a source.
- Pick Platforms and Categories from the options on the page, using `platforms`, `categories`, `category`, and `tags`. Do not invent a choice and do not type `allowed_categories_for_listing` into a field. If the category field is optional or the intake category is blank, leave it empty unless `categories` or `tags` matches an option. If a required category has no exact match, pick the closest suitable option when one reasonably fits. The row is `needs-human` with `no category option matches` only when no option is reasonable. Listing niches still come from `allowed_categories_for_listing`.
- If a logo or screenshot is rejected for its dimensions, resize the provided image with `python3 intake/fit_image.py` and upload the resized file.
- If a listing was created but left incomplete, reopen it and finish the missing fields when the answers are available.
- Common fields that are not routine: team size, revenue, customer count, founder LinkedIn, and a demo video URL. Fill them only from the intake. Leave an optional one blank. If one is required and not in the intake, record `needs-human` with the field name, so the founder can answer once for every directory that asks.
- A directory that asks for a phone, a postal address, or a funding amount is a skip unless the intake already contains that fact and the human said to use it.

The report and the listing do not mention a discount, a coupon, or a limited offer unless `pricing_summary` includes that offer in plain language.
