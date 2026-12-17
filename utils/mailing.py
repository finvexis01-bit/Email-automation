import time
import pytz
import random
import smtplib
import imaplib
import mimetypes

import jinja2

from datetime import datetime, timedelta

from email.mime.text import MIMEText
from email import utils, message_from_string
from email.utils import formataddr, make_msgid


from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend
from django.core.mail import get_connection, EmailMultiAlternatives

jinja_env = jinja2.Environment()


def send_mass_html_mail(subject: str, message: str, html_message, from_email, recipient_list: list):
    emails = []
    for recipient in recipient_list:
        email = EmailMultiAlternatives(subject, message, from_email, [recipient])
        email.attach_alternative(html_message, 'text/html')
        emails.append(email)

    return get_connection().send_messages(emails)


def test_email_credentials(email, password, host, port, imap_host):

    if settings.DEBUG and not getattr(settings, 'VERIFY_SMTP_IN_DEBUG', False):
        return (True, "valid")

    port = int(port)
    server = None

    try:
        # Port 465 (Zoho, Yahoo, most hosted mail) is implicit SSL; 587 uses STARTTLS.
        # Calling starttls() on a 465 connection hangs, so pick the right class.
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=30.0)
        else:
            server = smtplib.SMTP(host, port, timeout=30.0)
            server.starttls()

        server.login(email, password)

    except smtplib.SMTPAuthenticationError:
        return (False, "Invalid credentials. If two-factor authentication is on (Zoho: always "
                       "recommended), use an application-specific password, not your login password.")

    except Exception as e:
        return (False, f"An error occurred: {e}")

    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                pass

    if imap_host:
        try:
            with imaplib.IMAP4_SSL(imap_host) as client:
                client.login(email, password)

        except imaplib.IMAP4.error:
            return (False, "Invalid IMAP credentials. In Zoho Mail, enable IMAP access under "
                           "Settings > Mail Accounts > IMAP.")

        except Exception as e:
            return (False, f"Could not reach IMAP host: {e}")

    return (True, "valid credentials")


def send_email_with_attachments(subject, text_message, html_message, html_context={}, 
                                from_email=None, recipient_list=[], attachments=None, \
                                connection=None, imap_client:imaplib.IMAP4=None,
                                from_name=None, unsubscribe_email=None):
    # TODO: in the future enable user to save the sent mail to inbox
    subject_template = jinja_env.from_string(subject)
    subject = subject_template.render(html_context)
    
    html_template = jinja_env.from_string(html_message)
    html_message = html_template.render(html_context)

    plain_template = jinja_env.from_string(text_message)
    text_message = plain_template.render(html_context)

    headers = {}
    sender_address = from_email

    if from_email and '@' in from_email:
        # A Message-ID on the sender's own domain (instead of the server's hostname)
        # and a proper "Name <address>" From header both help inbox placement.
        headers['Message-ID'] = make_msgid(domain=from_email.split('@')[-1])

        if from_name:
            sender_address = formataddr((from_name, from_email))

    if unsubscribe_email:
        # Lets recipients opt out from the mail client's own "Unsubscribe" button.
        headers['List-Unsubscribe'] = f'<mailto:{unsubscribe_email}?subject=unsubscribe>'

    email = EmailMultiAlternatives(subject, text_message, sender_address, recipient_list,
                                   connection=connection or get_connection(), headers=headers)
    email.attach_alternative(html_message, "text/html") 

    # if imap_client:
    #     imap_client.append('INBOX.Sent', '\\Seen', imaplib.Time2Internaldate(time.time()), plain_template.encode('utf8'))

    if attachments:
        # Attach multiple files to the email
        for attachment in attachments:
            content_type, _ = mimetypes.guess_type(attachment.name)
            if content_type is None:
                content_type = 'application/octet-stream'  # Fallback content type

            attachment.seek(0) # the same file object is reused for every recipient
            email.attach(attachment.name.split('/')[-1], attachment.read(), content_type)
    
    
    return email.send()
    


def check_recipient_responded(email_address, start_date: datetime, end_date, imap_client: imaplib.IMAP4):
    """
        Given a mail id the function test if the 
        reipient has replied between a specified datetime4

        NOTE: start_date and end_date must be in UTC
    """

    imap_client.select("INBOX")
    # Search for emails based on sender and date range

    if imap_client is None:
        # Without IMAP we cannot tell who replied; treat as not responded.
        return False

    start_date = start_date.astimezone(pytz.UTC) if start_date.tzinfo else start_date.replace(tzinfo=pytz.UTC)
    end_date = end_date.astimezone(pytz.UTC) if end_date.tzinfo else end_date.replace(tzinfo=pytz.UTC)

    start_date_str = start_date.strftime("%d-%b-%Y")
    # IMAP BEFORE is exclusive and day-granular, so search up to the day after end_date.
    end_date_str = (end_date + timedelta(days=1)).strftime("%d-%b-%Y")

    # The old criteria used SENTSINCE twice, which only matched replies sent on the
    # day of the follow-up, so most repliers still got the follow-up.
    search_criteria = f'(FROM "{email_address}" SINCE "{start_date_str}" BEFORE "{end_date_str}")'
    result, email_ids = imap_client.search(None, search_criteria)
  
    if result == 'OK':
        email_ids = email_ids[0].split()

        if email_ids:
            for email_id in email_ids:
                # Fetch the email and process its sent date and time
                email_data = imap_client.fetch(email_id, "(BODY[HEADER.FIELDS (DATE)])")
                
                # Extract the sent date from email_data
                msg = message_from_string(email_data[1][0][1].decode("utf-8"))
            
                # sent_date_str = email_data[1][0][1].decode("utf-8").strip()
                # sent_date = datetime.strptime(sent_date_str, 'Date: %a, %d %b %Y %H:%M:%S %z')
                sent_date = datetime.fromtimestamp(utils.mktime_tz(utils.parsedate_tz(msg["Date"])))
            
                # Convert sent_date to the common timezone (UTC)
                sent_date = sent_date.astimezone(pytz.utc)
                # Compare the sent date with the desired start_datetime and end_datetime
                if start_date <= sent_date <= end_date:
                    return True
        
    return False