"""
Loads a 3-step cold outreach sequence for bookkeeping services into a user's
account, ready to be picked when creating a campaign:

    python manage.py seed_bookkeeping_templates you@yourfirm.com

Edit the wording in the web app afterwards (Templates). Running the command
again skips templates that already exist for that user.

Columns the templates use from your contact sheet (CSV/XLSX):
    Email       - required
    first_name  - optional, falls back to "there"
    company     - optional
    industry    - optional, plural phrase, e.g. "restaurants", "construction firms",
                  "dental practices" (falls back to "small businesses")
    city        - optional
"""

import json

from django.core.management.base import BaseCommand, CommandError

from automail.models import EmailTemplate
from user.models import User


SAMPLE_VARIABLES = json.dumps({
    "Email": "jane@acmeplumbing.com",
    "first_name": "Jane",
    "company": "Acme Plumbing",
    "industry": "plumbing and HVAC companies",
    "city": "Austin",
}, indent=2)

OPT_OUT = ('<div><br><span style="font-size: 12px; color: #777777;">'
           'If this isn\'t relevant, just reply "no thanks" and I won\'t email you again.'
           '</span></div>')

TEMPLATES = [
    {
        "name": "Bookkeeping 1 - intro",
        "subject": "{% if company %}{{company}}'s books{% else %}your books{% endif %}",
        "body": (
            "<div>Hi {{ first_name or 'there' }},</div><div><br></div>"
            "<div>I'm {{from_name}}. I run a bookkeeping practice that works with "
            "{% if industry %}{{industry}}{% else %}small businesses{% endif %}"
            "{% if city %} in and around {{city}}{% endif %}.</div><div><br></div>"
            "<div>Most owners I talk to are either catching up on months of uncategorised "
            "transactions or spending their evenings on reconciliations instead of running "
            "the business. We take that off your plate: monthly bookkeeping, bank reconciliations, "
            "and clean financial statements that are ready for your accountant at tax time.</div><div><br></div>"
            "<div>Would it be worth a 15-minute call to see if we could help "
            "{% if company %}{{company}}{% else %}your business{% endif %}?</div><div><br></div>"
            "<div>{{from_signature}}</div>" + OPT_OUT
        ),
    },
    {
        "name": "Bookkeeping 2 - follow-up",
        "subject": "Re: {% if company %}{{company}}'s books{% else %}your books{% endif %}",
        "body": (
            "<div>Hi {{ first_name or 'there' }},</div><div><br></div>"
            "<div>Just bringing this back to the top of your inbox. For most clients we "
            "can quote a fixed monthly fee after a short look at transaction volume, so there are "
            "no surprises.</div><div><br></div>"
            "<div>If you're behind on the books, we also do one-off clean-up and catch-up "
            "work before tax season.</div><div><br></div>"
            "<div>Open to a quick chat this week or next?</div><div><br></div>"
            "<div>{{from_signature}}</div>" + OPT_OUT
        ),
    },
    {
        "name": "Bookkeeping 3 - last note",
        "subject": "Re: {% if company %}{{company}}'s books{% else %}your books{% endif %}",
        "body": (
            "<div>Hi {{ first_name or 'there' }},</div><div><br></div>"
            "<div>I don't want to crowd your inbox, so this is my last note.</div><div><br></div>"
            "<div>If bookkeeping ever becomes a headache, whether that's a catch-up project, "
            "monthly reconciliations or year-end prep, just reply to this email and I'll get back to you.</div><div><br></div>"
            "<div>{{from_signature}}</div>" + OPT_OUT
        ),
    },
]


class Command(BaseCommand):
    help = "Create the bookkeeping cold outreach email templates for a user."

    def add_arguments(self, parser):
        parser.add_argument("user_email", help="Email address of the user account in this app")

    def handle(self, *args, **options):
        try:
            user = User.objects.get(email__iexact=options["user_email"])
        except User.DoesNotExist:
            raise CommandError(f"No user with email {options['user_email']}. Sign up in the web app first.")

        for data in TEMPLATES:
            _, created = EmailTemplate.objects.get_or_create(
                user=user,
                name=data["name"],
                defaults={
                    "subject": data["subject"],
                    "body": data["body"],
                    "variables": SAMPLE_VARIABLES,
                },
            )
            status = "created" if created else "already exists, skipped"
            self.stdout.write(f"{data['name']}: {status}")
