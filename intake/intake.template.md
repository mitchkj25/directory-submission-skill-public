# Intake

One file per product. The runner copies these fields and does not invent the rest.

```yaml
product_name:
website: https://
one_line: # max 100 characters, no hype
description_short: # max 160 characters
description_long: # optional. 500+ characters when you have them. The runner never pads or invents copy.
long_description_500: # optional alias for a directory that requires 500+ characters. Same rule: never pad.
category:
categories: [] # optional labels used to pick a Categories control
tags: []
platforms: [] # optional labels used to pick a Platforms control, such as Web or iOS
# Niches the product may be listed in. Broad: general, startup-launch, consumer-apps, saas.
# Specific niches (seo, mcp, ai-tools, newsletter, dev-tools, sports, outdoors, local, pm)
# are used only when listed here or named in category.
allowed_categories_for_listing: []
exclude_niches: []
pricing_summary: # free tier and starting price, in your own words
logo_url:
screenshot_urls: []
maker_name:
maker_role:
vendor_name: # name a directory asks for as the vendor. Use the name the site publishes.
company_name: # company or legal name, only if the site or the user supplies it
year_founded: # only if the site or the user states it. A copyright year is not enough.
launch_date: # launch or release date, only if the site or the user states it
tech_stack: [] # built with. Copy only technologies the site or page source shows.
field_sources: {} # where each routine value came from
routine_fields_confirmed: false # set true after the one ask for any routine field still missing
contact_email: # the dedicated inbox, not a personal mailbox
business_phone: # optional. Without it, directories that require a phone sort last.
business_address: # optional street, city, and ZIP. Without it, address directories sort last.
  street:
  city:
  zip:
social:
  x:
  linkedin:
do_not_say: [] # claims you cannot support
pricing_model: # free | freemium | paid | open-source
features: [] # short feature list, from the site
use_cases: [] # use cases the site names
target_audience: [] # who the product is for, in the founder's words
alternatives: [] # products it replaces, as the founder states them
video_url: # demo video, if one exists
maker_note: # first-person note written by the founder. The agent never writes it.
faqs: [] # optional question and answer pairs from the site
baseline_score: # free scan score from step 0. A zero is a real baseline.
paid_mode: false
# Default Chrome workflow uses the founder's signed-in session, including Google.
# signup_path is for the optional headless runner. email creates a directory password.
# email+google also clicks Sign in with Google in --browser-profile. GitHub and other providers stay off.
signup_path: off # off | email | email+google
signup_email: # defaults to contact_email. Say whose inbox this is with signup_inbox.
signup_inbox: agent # agent uses IMAP when configured. user goes to needs-human without IMAP.
google_account: # the Google account already signed in to the browser profile
```
