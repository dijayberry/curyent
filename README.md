# CURYENT - Event Networking Platform

**CURYENT** connects event clients with professional service providers — DJs, photographers, caterers, event venues, and tent rental companies — all in one place. Plan your perfect event by discovering, booking, and communicating with trusted providers seamlessly.

**Live site**: https://dijayberry.pythonanywhere.com

## How to Use CURYENT

### For Event Clients (People Planning Events)

**1. Get Started**
- Visit the CURYENT website and click **Sign In**
- Create an account and set up a passkey on your device (fingerprint, face unlock, device PIN, or security key)
- Choose your role as **Client**

**2. Discover Service Providers**
- Browse through curated sections: **DJs**, **Venues**, **Photographers**, **Tents**, and **Caterers**
- Use the **search bar** to find specific providers by name or type
- Click **View All** on any section to see every available provider

**3. Book a Provider**
- View provider profiles to see their services, ratings, and availability
- Submit a booking request with your event details (date, time, location, budget)
- Pay securely using **M-Pesa**

**4. Communicate & Manage**
- Use the built-in **Chat** to discuss event details directly with your provider
- Track all your bookings in the **Bookings** page
- Receive **Notifications** for booking status updates (accepted, declined, completed)

**5. Rate & Review**
- After your event, leave ratings and feedback to help other clients make informed decisions

---

### For Service Providers (DJs, Photographers, Caterers, etc.)

**1. Create Your Profile**
- Register with a passkey and choose your professional role: **DJ**, **Photographer**, **Caterer**, **Venue**, or **Tent Rental**
- Complete your profile with photos, services offered, pricing, and location
- Build your online presence to attract more clients

**2. Receive Booking Requests**
- Clients browsing your category can view your profile and send booking requests
- Get notified instantly when a new booking comes in

**3. Manage Your Bookings**
- View all incoming booking requests in your **Bookings** dashboard
- **Accept** or **decline** requests based on your availability
- Track upcoming events and past bookings

**4. Chat with Clients**
- Discuss event requirements, customize packages, and confirm details through real-time chat
- No need to switch to WhatsApp or another app — everything stays in CURYENT

**5. Get Paid**
- Use **Retry payout** only when CURYENT marks a request retryable; do not retry requests that are processing or need review
- Track payout status, including processing and review-required outcomes

**6. Build Your Reputation**
- Collect ratings and reviews from satisfied clients
- Higher ratings improve your visibility and attract more bookings

---

### For Administrators

**1. Access the Admin Panel**
- Go to `/admin/login` and enter the admin username and password configured privately for the deployment.

**2. Manage the Platform**
- **Dashboard**: View overall statistics — total users, bookings, conversations, and more
- **Analytics**: View successful public page views, approximate unique browsers, registrations, and daily trends. Collection begins after deployment; known crawlers and administrative/API/static requests are excluded where detectable.
- **Databases**: Browse non-secret records across 7 SQLite databases; password hashes, passkey material, national IDs, and API secrets are excluded from table data.
- **Users**: Search, edit, suspend/reactivate, or remove user accounts. Suspended accounts cannot use password/passkey login; active sessions are cleared on their next request.
- **Provider Profiles**: Review and update supported business profile and pricing fields. Price changes apply to future quotes; existing bookings retain their saved price snapshots.
- **Bookings**: Monitor bookings and service approvals; payment and payout statuses are callback-confirmed
- **Community**: Review and remove selected posts, reviews, and follow relationships
- **Messages & Alerts**: Review recent conversations, remove selected messages, and manage notification read state. Conversation access is for legitimate support/moderation use.
- **UI Settings**: Customize supported labels, the search description applied to all rendered pages, and global site colors, font, and corner styling without touching code. Refresh pages that were already open after saving appearance changes.
- **System**: View read-only database integrity and required-folder checks, download a private ZIP snapshot of all 7 SQLite databases before resetting, and manage system operations. Uploaded media and hosting secrets are not included.

---

## Benefits

### For Event Clients
- **One-stop solution**: Find all event services in one platform instead of searching multiple websites
- **Provider profiles**: Browse registered providers and their ratings
- **M-Pesa payments**: Check booking and payout status through the payment callbacks
- **Direct communication**: Chat with providers to clarify details before committing
- **Transparent ratings**: Read reviews from other clients before booking
- **Easy booking**: Submit requests and track status without phone calls or visits

### For Service Providers
- **More visibility**: Get discovered by clients actively looking for your services
- **No marketing cost**: Your profile works for you 24/7 without advertising expenses
- **Streamlined workflow**: Manage bookings, chat, and payments in one place
- **Build reputation**: Collect reviews that grow your credibility over time
- **M-Pesa payouts**: Receive provider payouts after service approval and Safaricom confirmation
- **Professional image**: A curated profile showcases your work and services

### For the Project
- **Growing network**: More users and providers create a stronger, more useful platform for everyone
- **Data-driven decisions**: Admin panel provides insights into user behavior and platform health
- **Customizable interface**: UI settings allow the platform to evolve without code changes
- **Community trust**: Rating and review system builds a self-regulating ecosystem
- **Scalable foundation**: Built with modular architecture that supports adding new service categories

## Booking Price Rules

- The server reads the provider's saved profile price when a booking is submitted; a price sent by the browser is not trusted.
- DJ and tent-package pricing is per event. A tent provider enters an amount per tent; the tent payout is that amount multiplied by the provider's registered tent inventory. Photographer, venue, and catering pricing uses elapsed 24-hour periods: exactly 24 hours is one billable day, and any time beyond a full 24-hour period is rounded up to another day. Start and end dates and times determine the duration; an omitted end date uses the start date. An end date/time that is not after the start date/time is rejected.
- Before discounts, the client charge is the rounded provider payout plus 22% of that payout. For daily providers, the payout is `daily rate × billable 24-hour periods`; for tents, it is `amount per tent × available tents` once per event. The charge is `payout × 1.22`; eligible discounts are subtracted from this gross charge afterward.
- Because Daraja M-Pesa accepts whole KES amounts, the charge and payout are rounded to the nearest whole shilling (half up). The platform fee is the rounded charge minus the rounded provider payout.
- Eligible single bookings receive either the existing 5% provider discount or 5% loyalty discount. Multi-bookings receive 10% per booking; the fifth booking also receives 5% off its already-discounted amount. Discounts are rounded to whole KES per booking.
- Each new booking saves the provider amount used for that booking and the billable-day count as a snapshot. A tent booking snapshots the amount for the provider's full registered inventory; older bookings are migrated with one billable day and are not repriced.

## Tech Stack

- **Backend**: Python 3.11 + Flask
- **Database**: SQLite (7 databases for different modules)
- **Payments**: M-Pesa STK Push for client payments and B2C for provider payouts
- **Authentication**: WebAuthn passkeys for new registrations and passkey sign-in; password sign-in remains available
- **Messaging**: SMS via Africa's Talking API for password recovery
- **Frontend**: HTML/CSS/JavaScript

## Prerequisites

- Python 3.11 or higher
- Git

## Local Development

1. **Clone the repository**:
   ```bash
   git clone <repository-url>
   cd curuent
   ```

2. **Create a virtual environment**:
   ```bash
   python -m venv venv
   venv\Scripts\activate  # On Windows
   # or
   source venv/bin/activate  # On macOS/Linux
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Set local secrets and passkey settings** before starting the server:
   - Generate a random secret with `python -c "import secrets; print(secrets.token_hex(32))"`.
   - PowerShell: `$env:SECRET_KEY = '<generated-secret>'; $env:WEBAUTHN_RP_ID = 'localhost'; $env:WEBAUTHN_ORIGIN = 'http://localhost:5000'`
   - macOS/Linux: `export SECRET_KEY='<generated-secret>' WEBAUTHN_RP_ID=localhost WEBAUTHN_ORIGIN=http://localhost:5000`
   - Set `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` in your local IDE run configuration or shell. Generate a hash by running `python -c "from getpass import getpass; from werkzeug.security import generate_password_hash; print(generate_password_hash(getpass('New admin password: ')))"`, then use a new, unique password when prompted. A plain password or local-only setting is not sent to the hosted app automatically.
5. **Run** `python curyent.py` and open http://localhost:5000 in your browser

## Environment Variables

The following environment variables can be configured:

| Variable | Description | Required |
|----------|-------------|----------|
| `AFRICASTALKING_USERNAME` | Africa's Talking username for SMS | Required for SMS |
| `AFRICASTALKING_API_KEY` | Africa's Talking API key for SMS | Required for SMS |
| `MPESA_CONSUMER_KEY` | Safaricom Daraja API consumer key | Required for M-Pesa payments |
| `MPESA_CONSUMER_SECRET` | Safaricom Daraja API consumer secret | Required for M-Pesa payments |
| `MPESA_SHORT_CODE` | M-Pesa shortcode for payments | Required for M-Pesa payments |
| `MPESA_PASSKEY` | M-Pesa STK Push passkey | Required for STK Push payments |
| `MPESA_ENVIRONMENT` | `sandbox` or `production` (defaults to `sandbox`) | Optional |
| `MPESA_CALLBACK_URL` | Public HTTPS URL for booking STK and B2C callbacks (for example `https://www.curyent.com/api/mpesa/callback`) | Optional; required for scheduled payouts if the canonical domain is not used |
| `MPESA_B2C_INITIATOR_NAME` | M-Pesa B2C initiator name | Required for B2C payouts |
| `MPESA_B2C_SECURITY_CREDENTIAL` | Encrypted M-Pesa B2C security credential | Required for B2C payouts |
| `SECRET_KEY` | Unique random Flask signing key; configure it outside source control | Required |
| `ADMIN_USERNAME` | Admin login username; configure outside source control | Required for admin login |
| `ADMIN_PASSWORD_HASH` | Werkzeug password hash for the admin password; never store the plain password in project source or Git | Required for admin login |
| `WEBAUTHN_RP_ID` | Passkey relying-party domain (`curyent.com` in production; `localhost` for local testing) | Required for passkeys |
| `WEBAUTHN_ORIGIN` | Exact browser origin (`https://www.curyent.com` in production) | Required for passkeys |
| `WEBPUSH_VAPID_PUBLIC_KEY` | Public VAPID key used by installed apps to subscribe | Required for background push |
| `WEBPUSH_VAPID_PRIVATE_KEY` | Private VAPID key; keep secret and out of Git | Required for background push |
| `WEBPUSH_VAPID_SUBJECT` | Contact URI for the push service (for example `mailto:dijayberry@curyent.com`) | Optional |

### Browser-profile account allowance

Each browser profile may register its first three accounts free. From deployment onward, CURYENT stores a random, HttpOnly browser-profile cookie and links newly registered accounts to its hash; pre-existing accounts are not retroactively counted. This is a practical browser-profile limit, not a physical-device lock: clearing site data, changing browsers, or using another profile can create a separate allowance. Signing out does not clear the profile cookie, and accounts already created remain usable after a paid pass expires.

Before creating an account beyond the free allowance, the signup form asks the user to confirm a one-time KSh 133 M-Pesa STK Push. A verified successful callback for exactly KSh 133 grants 30 days from the payment confirmation time; the pass does not auto-renew. After expiry, the existing accounts remain accessible, but another account cannot be registered on that profile until payment is confirmed. No simulated or sandbox payment can activate a pass: this feature requires valid Daraja credentials with `MPESA_ENVIRONMENT=production`. The callback endpoint is `https://www.curyent.com/api/mpesa/device-subscription/callback` and must be reachable over HTTPS. A prompt request or client-side success message alone does not activate the pass.

### Provider payout confirmation

Provider B2C payouts are not considered paid when Daraja merely accepts a request. CURYENT stores the payout request IDs and expected amount, then marks the booking paid only after a matching B2C result callback confirms the amount and transaction receipt. A failed result can be retried by the provider; a timeout or amount mismatch is held for manual review to avoid duplicate payouts. The `mpesa_b2c_payouts` table is created automatically.

`MPESA_CALLBACK_URL` is the callback base path. CURYENT appends `/b2c/result` and `/b2c/timeout`; both resulting URLs must be publicly reachable over HTTPS. With the default canonical host, these are `https://www.curyent.com/api/mpesa/callback/b2c/result` and `https://www.curyent.com/api/mpesa/callback/b2c/timeout`.

The recurring payout scheduler is not started by the WSGI web workers. On PythonAnywhere, create a scheduled task to run once per minute, using the hosted WSGI file to load its private environment settings before calling the one-cycle scheduler. For the existing `/var/www/www_curyent_com_wsgi.py` file, the command is:

```bash
cd /home/DijayBerry/curyent && python3.11 -c "import runpy; runpy.run_path('/var/www/www_curyent_com_wsgi.py'); from curyent import process_due_event_payouts; process_due_event_payouts()"
```

If the WSGI configuration file has a different path, substitute that path. The scheduled job only initiates payouts whose event end date and end time are present and within the two-hour window. Test this setup with Safaricom sandbox credentials and verify the callback updates a test booking before enabling live B2C credentials.

## Browser and Installed-App Notifications

Notifications continue to be saved in CURYENT's notification center. When the website is open, the home page shows a small in-page alert for new unread notifications. To receive system notifications while the installed app is closed, configure Web Push and opt in on that device from **Profile → Enable background alerts**. The browser will ask for notification permission; users can turn alerts off from the same control. Browsers only allow this where Web Push is supported, and iPhone/iPad users must install the site to the Home Screen first.

Generate a VAPID key pair once with Node.js installed, for example by running `npx --yes web-push generate-vapid-keys`. Set the resulting public and private keys as `WEBPUSH_VAPID_PUBLIC_KEY` and `WEBPUSH_VAPID_PRIVATE_KEY` in the hosting environment (or private WSGI configuration before the app import), and set `WEBPUSH_VAPID_SUBJECT` to a contact email. Keep the keys stable: changing them means each device must subscribe again. Install the updated Python requirements and reload the app after configuring these values. Without VAPID configuration, in-app notifications still work, but background push is unavailable.

Push messages carry the user's current unread-notification count. On installed-app platforms that support the Badging API, CURYENT updates the app icon badge in the background and refreshes it when the app opens or notifications are read. The website can send a number, but the operating system controls how that number is drawn; it may show `99+`, a different abbreviated count, or only a dot. CURYENT's in-page notification badges display `99+` for counts above 99. If background alerts do not arrive, verify the VAPID settings and `pywebpush` installation on the host, then use **Profile → Enable background alerts** in the installed app on that device; delivery also depends on browser/OS support and notification permission.

## Project PDFs

The generated project overview and stakeholder briefs are kept in `pdfs/`. To regenerate them from the project root, run `python generate_project_overview_pdf.py` for the overview or `python generate_stakeholder_pdfs.py` for the sponsor, licensing, and bank briefs. These scripts are optional documentation tools; they are not needed to run CURYENT.

## Deployment to PythonAnywhere (Free, No Credit Card)

PythonAnywhere is a free Python hosting platform that doesn't require a credit card.

### Step 1: Create a PythonAnywhere Account

1. Go to [https://www.pythonanywhere.com/](https://www.pythonanywhere.com/)
2. Click **"Sign up"** (top right)
3. Choose the **"Beginner"** plan (it's **free**)
4. Fill in your username (e.g., `dijayberry`), email, and password
5. Check your email to confirm your account
6. Log in to PythonAnywhere

### Step 2: Upload Your Code

1. In PythonAnywhere, click the **"Consoles"** tab
2. Click **"Open bash"** to open a terminal
3. Run these commands:
   ```bash
   git clone https://github.com/dijayberry/curyent.git
   cd curyent
   pip install -r requirements.txt
   ```

### Step 3: Configure the Web App

1. Click the **"Web"** tab
2. Click **"Add a new web app"**
3. Choose **"Manual configuration"** and select **Python 3.11**
4. Click **"Configure"**
5. Click the **"WSGI configuration file"** link
6. Replace all the content with the contents of `wsgi.py` from your project
7. Click **"Save"**

### Step 4: Set Environment Variables

1. In the **"Web"** tab, click **"Variables"** under **"Code"** section
2. Set `SECRET_KEY` to a new random value and set `WEBAUTHN_RP_ID=curyent.com` and `WEBAUTHN_ORIGIN=https://www.curyent.com`. Add any payment/SMS settings you use; use production payment credentials only if you intend to process live payments.
3. Keep credentials in the hosting provider's environment-variable settings or the private PythonAnywhere WSGI configuration; never put values in project source files or Git. If using the WSGI file, set these values before its `from curyent import app as application` import.
4. Set `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` in the same private environment settings. Generate the hash locally with Werkzeug's `generate_password_hash` using a new, unique admin password; configure the resulting hash on the host without committing it to the repository. Do not reuse the former hard-coded admin password.
5. If PythonAnywhere does not show an environment-variables section, add these lines to the hosted WSGI configuration file before the app import (use the actual values privately; this example is not a real password hash):

   ```python
   import os
   os.environ['ADMIN_USERNAME'] = 'your-admin-username'
   os.environ['ADMIN_PASSWORD_HASH'] = 'paste-the-generated-werkzeug-hash-here'
   ```

   The hosted WSGI configuration file is separate from the repository's `wsgi.py`; never upload it to GitHub. Set the same variables in your local IDE run configuration to use the same admin account locally.
6. Click **"Save"**

### Step 5: Reload the Web App

1. Click the **"Reload"** button at the top of the **"Web"** tab
2. Your app will be live at: **https://dijayberry.pythonanywhere.com**

### Free Domain

Your app will be available at:

**https://dijayberry.pythonanywhere.com**

New-account passkeys are configured for **https://www.curyent.com**. WebAuthn proves control of an authenticator on that site; it does not verify a user's legal identity, phone number, or submitted profile details. SMS OTP remains in use for password recovery.

This free domain includes:
- Automatic HTTPS/SSL certificate
- No credit card required
- Free forever (with monthly quota limits)

### Setting up Custom Domain (www.curyent.com) — Optional

If you later want to use a custom domain like `www.curyent.com`:

1. **In PythonAnywhere**, go to the **"Web"** tab → **"Domains"** section
2. Add your custom domain
3. **Configure DNS** at your domain registrar to point to PythonAnywhere's servers
4. PythonAnywhere will provide the DNS records you need


## Database Notes

- The application uses SQLite databases stored in the `base/` directory
- Databases are created automatically on first run
- For production, consider migrating to PostgreSQL for better scalability
- The `/reset-databases` endpoint can reset all databases (use with caution)

## Production Considerations

- **File Uploads**: Currently stored locally. For production, consider using cloud storage (AWS S3, Cloudinary)
- **Database**: SQLite works for small-scale deployments. For high traffic, migrate to PostgreSQL
- **Background Tasks**: WSGI does not start the payout scheduler. Configure a one-minute hosted scheduled task or a dedicated worker; never start an uncoordinated payout loop in each WSGI worker.
- **Secrets**: Never commit API keys to version control. Use environment variables

## License

Private project
