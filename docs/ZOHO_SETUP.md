# Cold outreach for bookkeeping services with Zoho Mail

This guide takes you from a fresh clone to a running bookkeeping outreach
campaign (first email plus 2 follow-ups) sent through your Zoho Mail account.

## 1. Prepare Zoho Mail

1. **Use your own domain** (for example `you@yourfirm.com`), not a free
   `@zohomail.com` address. Cold email from free addresses lands in spam.
2. **Set up SPF, DKIM and DMARC** for that domain in Zoho Mail Admin Console >
   Domains > *your domain* > Email Configuration. Zoho shows the exact DNS
   records to add. Without them, most of your emails go to spam.
3. **Turn on IMAP**: Zoho Mail > Settings > Mail Accounts > IMAP > enable IMAP
   access. The app uses IMAP to see who replied, so follow-ups skip them.
4. **Create an app password** if two-factor authentication is on (it should be):
   accounts.zoho.com > Security > App Passwords > Generate. Use it instead of
   your login password.
5. **Use the right servers** for the region you sign in to:

   | You sign in at   | SMTP host (port 465)  | IMAP host              |
   |------------------|-----------------------|------------------------|
   | zoho.com         | `smtppro.zoho.com`    | `imappro.zoho.com`     |
   | zoho.eu          | `smtppro.zoho.eu`     | `imappro.zoho.eu`      |
   | zoho.in          | `smtppro.zoho.in`     | `imappro.zoho.in`      |
   | zoho.com.au      | `smtppro.zoho.com.au` | `imappro.zoho.com.au`  |

   These are for addresses on your own domain. A personal `@zohomail.com`
   address uses `smtp.zoho.com` / `imap.zoho.com` instead. The configuration
   screen has all of these in its dropdowns.

## 2. Respect Zoho's sending limits

Zoho blocks outgoing mail for accounts that look like bulk senders, and
unblocking can take days. The app waits a random 60 to 180 seconds between
emails (about 30 an hour). Also:

- **Warm up a new mailbox.** Start with about 20 emails a day and add about 10 a
  day each week. Don't go above about 100 cold emails a day per mailbox.
- **Split your lead list** into one sheet per day rather than one huge campaign.
- **Clean your list.** Bounces hurt your reputation the most. The app drops
  invalid addresses and domains without mail servers, but verify bought lists too.
- Change the pacing in `.env` with `EMAIL_SEND_DELAY_MIN` / `EMAIL_SEND_DELAY_MAX`
  (seconds).

## 3. Stay compliant

Cold email to businesses is legal in the US (CAN-SPAM) if you:

- use your real name, business name and a truthful subject line;
- include your **physical business address**, so put it in the signature you
  set on the email configuration screen;
- honour opt-outs. Every template ends with an opt-out line, and each email carries
  a `List-Unsubscribe` header. Remove anyone who opts out from future sheets.

In the UK/EU (PECR/GDPR) and Canada (CASL) the rules are stricter. Check them
before emailing prospects there.

## 4. Install and run

Requires Python 3.10 or 3.11 (the pinned Django 4.0 and pandas 2.0 do not install on newer versions) and Redis. On Ubuntu:

```bash
sudo apt install redis-server python3-venv
```

```bash
git clone <this repo> && cd Email-automation
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

Create `email_automation/.env`:

```
DEBUG=1
SECRET_KEY="<generate: python -c 'from django.core.management.utils import get_random_secret_key as k; print(k())'>"
FIELD_ENCRYPTION_KEY="<generate: python -c 'import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'>"
EMAIL_SEND_DELAY_MIN=60
EMAIL_SEND_DELAY_MAX=180
VERIFY_SMTP_IN_DEBUG=1
```

`DEBUG=1` is fine for running it on your own computer or a private server.
It uses SQLite and a local Redis, and keeps uploads in `media/`. Even in
DEBUG, **campaign emails are really sent through Zoho**. Only the app's own
account emails (sign-up verification) are printed to the console.
`VERIFY_SMTP_IN_DEBUG=1` makes the configuration screen test your Zoho login
when you save it.

Then run, each in its own terminal:

```bash
python manage.py migrate
```

```bash
python manage.py tailwind install && python manage.py tailwind start
```

```bash
python manage.py runserver
```

```bash
celery -A email_automation worker -l info -B --scheduler django_celery_beat.schedulers:DatabaseScheduler
```

The Celery worker is what sends the scheduled emails, so keep it running
(a server or an always-on machine) for as long as your campaigns are scheduled.

## 5. Create your account and load the bookkeeping templates

1. Open http://localhost:8000, sign up and verify. In DEBUG the verification
   link is printed in the `runserver` terminal.
2. Load the bookkeeping sequence into your account:

   ```bash
   python manage.py seed_bookkeeping_templates you@yourfirm.com
   ```

   This creates **Bookkeeping 1 - intro**, **Bookkeeping 2 - follow-up** and
   **Bookkeeping 3 - last note**. Edit the wording under *Templates*.
3. *Email configuration* > add your Zoho address, app password, hosts from the
   table above, port 465, and a signature with your name, firm, phone and
   physical address.

## 6. Run a campaign

1. Build a sheet like [`sample-bookkeeping-leads.csv`](sample-bookkeeping-leads.csv).
   The columns are `Email` (required), `first_name`, `company`, `industry` and `city`.
   Write `industry` as a plural phrase that fits "works with ___", for example
   `restaurants`, `dental practices` or `construction firms`.
   Empty cells are fine; the templates fall back to generic wording.
2. *Campaigns* > create a campaign and upload the sheet.
   - Step 1: template **Bookkeeping 1 - intro**, scheduled for a weekday morning
     in your prospects' time zone.
   - Follow-up: **Bookkeeping 2**, 3–4 days later, rule **Reply for not responded**.
   - Follow-up: **Bookkeeping 3**, about 7 days after that, rule **Reply for not responded**.
3. Send yourself a test first: put your own address in a one-row sheet.

Replies land in your normal Zoho inbox. Anyone who replied, including "no thanks",
is skipped by the follow-ups.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Invalid credentials" when saving | Use an app password; check the region (`.com` vs `.eu`/`.in`) and `smtppro` vs `smtp`. |
| "Invalid IMAP credentials" | Enable IMAP in Zoho settings. |
| Follow-up shows "IMAP login failed ... Follow-up not sent" | Same as above. Follow-ups that skip repliers will not go out blind. |
| Zoho says "Unusual activity / outgoing blocked" | Stop campaigns, unblock in Zoho, then send fewer emails per day and raise the delay. |
| Nothing sends at the scheduled time | The Celery worker (with `-B`) and Redis must both be running. |
