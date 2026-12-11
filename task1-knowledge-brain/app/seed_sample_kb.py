"""Sample Brilliant Directories knowledge corpus for offline demos and reproducible evaluations."""

from __future__ import annotations

from app.db import Database, utc_now
from ingestion.crawler import index_parsed_article
from ingestion.parser import parse_article_html
from retrieval.embeddings import EmbeddingEngine


SAMPLE_ARTICLES: list[dict] = [
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031001-upload-website-logo",
        "lastmod": "2026-09-12",
        "html": """
        <html><head><title>How to Upload or Update Your Website Logo</title></head>
        <body><article>
          <h1>How to Upload or Update Your Website Logo</h1>
          <p>You can update your website header logo, mobile logo, and favicon directly inside Design Settings.</p>
          <h2>Steps to Change the Header Logo</h2>
          <ol>
            <li>Log into the Admin Dashboard and open <strong>Settings &gt; Design Settings</strong>.</li>
            <li>Select the <strong>General</strong> tab and scroll to <strong>Website Logo</strong>.</li>
            <li>Click <strong>Upload Image</strong> and select a PNG or SVG file (recommended max height 80px).</li>
            <li>Click <strong>Save Changes</strong> in the top-right corner.</li>
          </ol>
          <img src="https://support.brilliantdirectories.com/assets/design-settings-logo.png" alt="Design Settings Website Logo panel" />
          <h2>Troubleshooting Cache Delays</h2>
          <p>If the old logo still appears after saving, click <strong>Refresh Cache</strong> under Dashboard Quick Actions or clear your browser cache.</p>
        </article></body></html>
        """,
        "image_descriptions": [
            {
                "vision_description": "Admin panel Design Settings -> General tab showing the 'Header Logo Height (px)' numeric input set to 65, 'Enable Sticky Header' toggle switched ON, and the blue 'Save Design Changes' button at top right.",
                "uncertain": False,
            }
        ],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031002-configure-stripe-payment-gateway",
        "lastmod": "2026-10-01",
        "html": """
        <html><head><title>Configure Stripe Payment Gateway and Refunds</title></head>
        <body><article>
          <h1>Configure Stripe Payment Gateway and Refunds</h1>
          <p>Brilliant Directories supports Stripe, PayPal, and Authorize.net for member subscriptions and pay-per-post billing.</p>
          <h2>Connecting Stripe API Keys</h2>
          <ol>
            <li>Navigate to <strong>Finance &gt; Payment Settings</strong> in the Admin Dashboard.</li>
            <li>Choose <strong>Stripe</strong> from the Active Payment Gateway dropdown.</li>
            <li>Paste your <strong>Publishable Key</strong> and <strong>Secret Key</strong> from your Stripe Dashboard.</li>
            <li>Enable <strong>Test Mode</strong> only while verifying checkout flows, then switch to Live Mode.</li>
          </ol>
          <img src="https://support.brilliantdirectories.com/assets/stripe-webhook-toggle.png" alt="Stripe Payment Settings webhook toggle" />
          <h2>Issuing Member Refunds</h2>
          <p>To refund a member invoice, go to <strong>Finance &gt; Transaction History</strong>, click <strong>Actions &gt; Issue Refund</strong> next to the paid invoice, and confirm the amount. Subscription cancellations stop future renewals immediately but do not automatically refund past charges unless a refund is processed.</p>
          <h2>Troubleshooting Failed Payments</h2>
          <p>Common payment failures occur when Stripe webhook endpoints are missing or Test Mode keys are mixed with Live Mode keys. Check <strong>Finance &gt; Gateway Logs</strong> for exact decline codes.</p>
        </article></body></html>
        """,
        "image_descriptions": [
            {
                "vision_description": "Finance -> Payment Settings screen showing the Stripe configuration form with fields 'Publishable Key', 'Secret Key', 'Webhook Signing Secret (whsec_...)', and a checkbox labeled 'Sync Failed Invoice Retries Automatically'.",
                "uncertain": False,
            }
        ],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031003-member-search-filters-and-location",
        "lastmod": "2026-10-15",
        "html": """
        <html><head><title>Configuring Member Search Filters and Location Search</title></head>
        <body><article>
          <h1>Configuring Member Search Filters and Location Search</h1>
          <p>You can customize directory search results by enabling category filters, sub-category dropdowns, keyword search, and Google Maps radius location filtering.</p>
          <h2>Built-in Search Filter Settings</h2>
          <ul>
            <li><strong>Category &amp; Sub-Category Filters:</strong> Enabled under <strong>Settings &gt; Advanced Settings &gt; Search Results Filters</strong>.</li>
            <li><strong>Radius / Distance Search:</strong> Requires a valid Google Maps Places API Key configured under <strong>Settings &gt; General Settings &gt; Integrations</strong>.</li>
            <li><strong>Sort Order:</strong> Results can sort by Membership Plan Priority, Verified Status, Alphabetical, or Distance.</li>
          </ul>
          <h2>Limitations of Native Search</h2>
          <p>Native search matches profile fields, categories, and tags using SQL keyword matching. Semantic AI search, faceted multi-attribute sliders (e.g., custom price range sliders), and instant autocomplete across custom post fields are not built-in settings and require custom widget or API development.</p>
          <table>
            <thead><tr><th>Search Capability</th><th>Native Support</th><th>Configuration Path</th></tr></thead>
            <tbody>
              <tr><td>Top-level &amp; Sub-category Dropdowns</td><td>Supported via Settings</td><td>Toolbox &gt; Sidebar Manager</td></tr>
              <tr><td>Location Radius (Miles/KM)</td><td>Supported with Google Maps Key</td><td>Settings &gt; General &gt; Integrations</td></tr>
              <tr><td>AI Semantic / Natural Language Search</td><td>Not Supported Natively</td><td>Requires Custom Integration</td></tr>
            </tbody>
          </table>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031004-mobile-responsive-layout-settings",
        "lastmod": "2026-09-28",
        "html": """
        <html><head><title>Optimizing Mobile Responsive Layout and Navigation</title></head>
        <body><article>
          <h1>Optimizing Mobile Responsive Layout and Navigation</h1>
          <p>All Brilliant Directories themes include Bootstrap responsive grids, mobile slide-out menus, and configurable mobile sticky action bars.</p>
          <h2>Built-in Mobile Controls</h2>
          <ol>
            <li>Open <strong>Settings &gt; Design Settings &gt; Mobile Settings</strong>.</li>
            <li>Toggle <strong>Show Search Module on Mobile Homepage</strong> to ON so visitors see the search bar immediately without tapping the menu.</li>
            <li>Adjust <strong>Mobile Results Per Row</strong> (1 or 2 columns) under <strong>Search Results Design</strong>.</li>
          </ol>
          <img src="https://support.brilliantdirectories.com/assets/mobile-settings-panel.png" alt="Mobile Settings controls" />
          <h2>Custom Mobile Behavior Limitations</h2>
          <p>Built-in settings adjust column counts, sticky headers, and homepage search visibility. Custom gesture drawers, native iOS/Android apps, or bespoke mobile map-split views require custom CSS/JavaScript widget work.</p>
        </article></body></html>
        """,
        "image_descriptions": [
            {
                "vision_description": "Design Settings -> Mobile Settings panel showing toggles: 'Show Search Module on Mobile Homepage' (ON), 'Mobile Sticky Call-to-Action Footer' (OFF), and dropdown 'Mobile Menu Position: Slide Left'.",
                "uncertain": False,
            }
        ],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031005-automated-email-notifications-and-templates",
        "lastmod": "2026-10-08",
        "html": """
        <html><head><title>Managing Automated Email Notifications and Templates</title></head>
        <body><article>
          <h1>Managing Automated Email Notifications and Templates</h1>
          <p>Configure transactional emails sent to members and admins for signups, password resets, billing receipts, and lead notifications.</p>
          <h2>Editing Built-in Email Templates</h2>
          <ol>
            <li>Go to <strong>Emails &gt; Email Templates</strong> in the Admin Dashboard.</li>
            <li>Search for the system template such as <code>member-welcome</code> or <code>invoice-paid</code>.</li>
            <li>Customize the subject line, HTML body, and merge variables like <code>%%%first_name%%%</code>.</li>
          </ol>
          <h2>Order and Webhook Notifications</h2>
          <p>Built-in templates cover membership signups, renewals, and member leads. Multi-item e-commerce cart checkout notifications, split-vendor order emails, and custom ERP shipping alerts are not built-in and require custom webhooks or Zapier/API integration.</p>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031006-custom-domain-and-ssl-setup",
        "lastmod": "2026-09-20",
        "html": """
        <html><head><title>Connecting a Custom Domain and Enabling SSL</title></head>
        <body><article>
          <h1>Connecting a Custom Domain and Enabling SSL</h1>
          <p>Point your custom domain to Brilliant Directories using an A Record and enable automatic SSL certificates.</p>
          <h2>DNS Configuration Steps</h2>
          <ol>
            <li>Copy your site's dedicated IP address from <strong>Settings &gt; Domain Manager</strong>.</li>
            <li>Create an <strong>A Record</strong> for <code>@</code> pointing to the IP address and a <strong>CNAME</strong> for <code>www</code> pointing to your root domain.</li>
            <li>Wait up to 24 hours for DNS propagation, then click <strong>Activate SSL Certificate</strong> inside Domain Manager.</li>
          </ol>
          <h2>Troubleshooting Mixed Content Warnings</h2>
          <p>If the padlock icon shows insecure content after SSL activation, check <strong>Design Settings</strong> for any hardcoded <code>http://</code> image URLs and update them to <code>https://</code>.</p>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031007-membership-plans-and-feature-permissions",
        "lastmod": "2026-10-10",
        "html": """
        <html><head><title>Setting Up Membership Plans and Permissions</title></head>
        <body><article>
          <h1>Setting Up Membership Plans and Permissions</h1>
          <p>Control pricing tiers, billing cycles, profile field visibility, and post limits per membership level.</p>
          <h2>Creating or Editing a Membership Plan</h2>
          <ol>
            <li>Open <strong>Finance &gt; Membership Plans</strong> and click <strong>Edit</strong> on an existing plan or <strong>New Plan</strong>.</li>
            <li>Set Monthly, Quarterly, or Annual pricing and optional Free Trial days.</li>
            <li>Under <strong>Post Publishing</strong>, toggle which post types (Articles, Coupons, Events, Products) members in this plan can publish.</li>
          </ol>
          <h2>Upgrading or Downgrading Existing Members</h2>
          <p>Admins can switch a member's plan under <strong>Members &gt; Search Members &gt; Quick Edit</strong>. Prorated billing adjustments apply automatically when Stripe is the active gateway.</p>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031008-bulk-import-members-csv",
        "lastmod": "2026-09-15",
        "html": """
        <html><head><title>Importing Members in Bulk Using a CSV File</title></head>
        <body><article>
          <h1>Importing Members in Bulk Using a CSV File</h1>
          <p>Import existing member lists into your directory via CSV upload without writing scripts.</p>
          <h2>CSV Formatting Requirements</h2>
          <ul>
            <li>File must be UTF-8 encoded <code>.csv</code> under 20 MB per batch.</li>
            <li>Required columns include <code>email</code>, <code>subscription_id</code>, and at least one name or company field.</li>
            <li>Go to <strong>Members &gt; Import Members</strong>, upload the file, and map each column before starting the import.</li>
          </ul>
          <h2>Troubleshooting Duplicate Emails</h2>
          <p>If an email address already exists, choose <strong>Skip Existing</strong> or <strong>Update Existing Profile</strong> during Step 2 of the import wizard.</p>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031009-webhooks-and-rest-api-integration",
        "lastmod": "2026-10-18",
        "html": """
        <html><head><title>Using Webhooks and the Member REST API</title></head>
        <body><article>
          <h1>Using Webhooks and the Member REST API</h1>
          <p>Connect external CRMs, automation tools, and custom checkout workflows using Brilliant Directories Webhooks and REST API keys.</p>
          <h2>Generating an API Key</h2>
          <ol>
            <li>Go to <strong>Developer Hub &gt; API Keys</strong> and click <strong>Generate New API Key</strong>.</li>
            <li>Pass the key in the <code>X-Api-Key</code> HTTP header for member CRUD endpoints.</li>
          </ol>
          <h2>Supported Webhook Events</h2>
          <p>Built-in webhooks fire on member signup, profile update, subscription cancellation, and form submission. Custom multi-step e-commerce checkout states (e.g., partial shipment or split payment escrow) are not native webhook triggers and require custom server middleware.</p>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
    {
        "url": "https://support.brilliantdirectories.com/support/solutions/articles/12000031010-checkout-and-ecommerce-limitations",
        "lastmod": "2026-10-22",
        "html": """
        <html><head><title>Checkout Workflows and E-Commerce Add-On Capabilities</title></head>
        <body><article>
          <h1>Checkout Workflows and E-Commerce Add-On Capabilities</h1>
          <p>Understand what Brilliant Directories supports natively for checkout versus when custom development or third-party integration is required.</p>
          <h2>Built-in Checkout Capabilities</h2>
          <ul>
            <li>Single-item membership signup checkout and paid lead purchases.</li>
            <li>Digital product listings via the Classifieds / Products post type (display price + external link or inquiry form).</li>
            <li>Promo/coupon codes for membership plans under <strong>Finance &gt; Promo Codes</strong>.</li>
          </ul>
          <h2>E-Commerce Limitations</h2>
          <p>Brilliant Directories does not include a native multi-item shopping cart, real-time shipping carrier rate calculator (UPS/FedEx), or multi-currency inventory stock deduction at checkout. Implementing a full multi-item cart with custom checkout steps requires integrating an external e-commerce engine (such as Shopify/Stripe Checkout) or custom widget development.</p>
        </article></body></html>
        """,
        "image_descriptions": [],
    },
]


def seed_sample_corpus(db: Database, embedder: EmbeddingEngine, *, force: bool = False) -> dict:
    """Index the sample Brilliant Directories articles into Task 1's SQLite store."""
    added = 0
    updated = 0
    unchanged = 0
    now = utc_now()

    for item in SAMPLE_ARTICLES:
        parsed = parse_article_html(item["html"], item["url"], last_modified=item["lastmod"])
        img_records = []
        for idx, img in enumerate(parsed.images):
            meta = (
                item["image_descriptions"][idx]
                if idx < len(item["image_descriptions"])
                else {}
            )
            img_records.append(
                {
                    "image_id": img.image_id,
                    "image_url": img.image_url,
                    "local_path": "",
                    "alt_text": img.alt_text,
                    "section_heading": img.section_heading,
                    "surrounding_text": img.surrounding_text,
                    "position_index": img.position_index,
                    "vision_description": meta.get(
                        "vision_description",
                        f"Screenshot for {parsed.title}: {img.alt_text}",
                    ),
                    "uncertain": bool(meta.get("uncertain", False)),
                    "image_hash": "",
                }
            )

        status = index_parsed_article(
            db,
            embedder,
            parsed,
            image_records=img_records,
            chunk_strategy="heading_aware",
            force_reprocess=force,
        )
        with db.session() as conn:
            conn.execute(
                """
                INSERT INTO ingestion_manifest(url, lastmod, content_hash, status, attempts, discovered_at, updated_at)
                VALUES (?, ?, ?, 'completed', 1, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    lastmod=excluded.lastmod,
                    content_hash=excluded.content_hash,
                    status='completed',
                    updated_at=excluded.updated_at
                """,
                (parsed.url, parsed.last_modified, parsed.content_hash, now, now),
            )
        if status == "added":
            added += 1
        elif status == "updated":
            updated += 1
        else:
            unchanged += 1

    return {"added": added, "updated": updated, "unchanged": unchanged, "total": len(SAMPLE_ARTICLES)}
