import io
import json
import time
import random
import imaplib
import smtplib
import requests
import traceback
import pandas as pd

from email.mime.text import MIMEText

from celery import shared_task
from celery.utils.log import get_task_logger

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.core.files.storage import default_storage
from django.core.mail import send_mass_mail, send_mail
from django.core.mail.backends.smtp import EmailBackend

from django_celery_beat.models import PeriodicTask

from automail.models import (EmailCampaignTemplate, EmailTemplateAttachment, 
                                EMAIL_SEND_RULES)

from .common import get_plain_text_from_html, is_valid_mail
from .mailing import send_mass_html_mail, send_email_with_attachments, check_recipient_responded

logger = get_task_logger(__name__)


@shared_task
def send_html_mail_celery(subject, message, html_message, from_email=None, recipient_list=[]):
    send_mass_html_mail(subject, message, html_message, from_email, recipient_list)


@shared_task
def send_mass_mail_celery(subject, message, from_email=None, recipient_list=[]):
    send_mass_mail([(subject, message, from_email, recipient_list)])


@shared_task
def send_mail_celery(subject, message, from_email=None, recipient_list=[]):
    logger.log(1, f"log: {recipient_list}")
    send_mail(subject, message, from_email=from_email, recipient_list=recipient_list)


@shared_task
def send_attachment_mail_celery(subject, message, html_message, context={}, from_email=None, recipient_list=[], attachments=[]):

    try:
        send_email_with_attachments(subject, message, html_message, context, from_email, recipient_list, attachments)
    except Exception:
        pass


@shared_task(name='disable_periodic_task')
def disable_periodic_task(taskid):

	with transaction.atomic():
		try:
			task = PeriodicTask.objects.get(name=taskid)

		except PeriodicTask.DoesNotExist:
			return

		task.enabled = False
		task.save()
                

@transaction.atomic
@shared_task(name='run_schedule_email')
def run_schedule_email(campaign_id):

    if settings.DEBUG:
        logger.info(f"working {campaign_id}")

    imap_client = None
    sent_count = None
    try:
        campaign = EmailCampaignTemplate.objects.get(id=campaign_id)
        sent_count = campaign.sent_count
        subject = campaign.template.subject
        body = campaign.template.body
        sheet = campaign.campaign.file
        extension = sheet.name.split('.')[-1]

        if campaign.schedule == False:
             return

        # Read the contact sheet straight from storage. This works for local disk
        # and for cloud buckets alike, instead of downloading it over HTTP.
        with sheet.open('rb') as f:
            raw = f.read()

        if extension.lower() == 'csv':
            data = pd.read_csv(io.BytesIO(raw))

        elif extension.lower() == 'xls':
            data = pd.read_excel(io.BytesIO(raw))

        elif extension.lower() == 'xlsx':
            data = pd.read_excel(io.BytesIO(raw), engine='openpyxl')
             
        else:
            logger.info(f"File doesn't have proper extension")
            raise Exception("File doesn't have a csv, xls, or xlsx extension")

        email_lookup = campaign.campaign.email_lookup

        data = data.drop_duplicates(subset=[email_lookup]) # drop duplicate emails
      
        data[email_lookup] = data[email_lookup].apply(is_valid_mail)
        # Remove rows with invalid email addresses (where 'Email' is None)
        data = data.dropna(subset=[email_lookup])

        # print("data: ", data)
       
        first_schedule = EmailCampaignTemplate.objects.filter(campaign=campaign.campaign).first().schedule
        now_time = timezone.now()

        try:
            imap_client = imaplib.IMAP4_SSL(campaign.email.imap_host)
            imap_client.login(campaign.email.email, campaign.email.password)
        
        except Exception as e:
            logger.info(f"IMAP login failed: {e}")
            imap_client = None

        if imap_client is None and campaign.email_send_rule != EMAIL_SEND_RULES.ALL:
            # A follow-up that should skip people who replied must never go out
            # blind, or prospects who already answered get chased again.
            campaign.error = (campaign.error or '') + "\nIMAP login failed, so replies could not be checked. Follow-up not sent."
            campaign.scheduled = False
            campaign.save()
            return

        if campaign.email_send_rule == EMAIL_SEND_RULES.ALL:
            pass

        elif campaign.email_send_rule == EMAIL_SEND_RULES.NOT_RESPONDED:
            data['has_responded'] = data[email_lookup].apply(check_recipient_responded, args=(first_schedule, now_time, imap_client))
            data = data.dropna(subset=[email_lookup]) # remove invalid email
            # Remove rows where the recipient has not responded
            data = data[~data['has_responded']]
            data = data.drop(columns='has_responded')

        elif campaign.email_send_rule == EMAIL_SEND_RULES.RESPONDED:
            data['has_responded'] = data[email_lookup].apply(check_recipient_responded, args=(first_schedule, now_time, imap_client))
            data = data.dropna(subset=[email_lookup]) # remove invalid email
            # Remove rows where the recipient has responded
            data = data[data['has_responded']]
            data = data.drop(columns='has_responded')

        plain_body = get_plain_text_from_html(body)
       

        # Blank cells come through as NaN; render them as empty strings so
        # "{% if company %}" and "Hi {{first_name}}" behave as expected.
        data = data.fillna('')

        delay_min = getattr(settings, 'EMAIL_SEND_DELAY_MIN', 0)
        delay_max = max(getattr(settings, 'EMAIL_SEND_DELAY_MAX', 0), delay_min)
        unsubscribe_email = campaign.email.email if getattr(settings, 'EMAIL_ADD_LIST_UNSUBSCRIBE', True) else None

        html_context = {
            'from_name': campaign.email.name,
            'from_email': campaign.email.email,
            'from_signature': campaign.email.signature,
        }

        smtp_settings = {
                'host': campaign.email.host,
                'port': campaign.email.port,
                'use_ssl': True if campaign.email.port == 465 else False,
                'use_tls': True if campaign.email.port == 587 else False,
                'username': campaign.email.email,
                'password': campaign.email.password,
        }

        attachments = []
        attachment_names = EmailTemplateAttachment.objects.filter(template=campaign.template).values_list('attachment', flat=True)
        
        for attachment_name in attachment_names:
            attachment = default_storage.open(attachment_name)
            attachments.append(attachment)


        for index, (_, row_dict) in enumerate(data.iterrows()):
            email_address = row_dict[campaign.campaign.email_lookup]
            recipient_list = [email_address]

            if index > 0 and delay_max > 0:
                # Space sends out. Zoho (like most providers) blocks outgoing mail
                # for accounts that send bursts of near-identical messages.
                time.sleep(random.uniform(delay_min, delay_max))

            if campaign.smtp_error_count > 10:
                campaign.error = (campaign.error or '') + "\nToo many failed emails"
                campaign.campaign.discontinued = True
                campaign.campaign.save()
                campaign.scheduled = False
                campaign.sent_count = sent_count
                campaign.save()         
                return

            try:
            
                connection = EmailBackend(fail_silently=False, **smtp_settings)

                html_context.update(row_dict.to_dict())

                send_email_with_attachments(
                    subject=subject,
                    text_message=plain_body,
                    html_message=body,
                    html_context=html_context,
                    from_email=campaign.email.email,
                    recipient_list=recipient_list,
                    attachments=attachments,
                    connection=connection,
                    imap_client=imap_client,
                    from_name=campaign.email.name,
                    unsubscribe_email=unsubscribe_email,
                )
                # logger.info(f"mail sent")

                sent_count += 1
                

            except (smtplib.SMTPAuthenticationError) as e:
                logger.info(f"Auth error {e}")
                campaign.campaign.discontinued = True
                campaign.campaign.save()
                campaign.error = (campaign.error or '') + '\nAuthentication error'
                campaign.save()
                return

            except (smtplib.SMTPSenderRefused, smtplib.SMTPRecipientsRefused) as e:
                logger.info(f"sender refused {e}")
                campaign.smtp_error_count += 1
                campaign.failed_emails += f"{email_address}, "
                campaign.save()         

            except Exception as e:
                campaign.failed_count += 1
                campaign.failed_emails += f"{email_address}, "
                campaign.save() 
                logger.info(f"exception: {e}")


        campaign.completed = True
        campaign.scheduled = False
        campaign.sent_count = sent_count
        campaign.save()

    except EmailCampaignTemplate.DoesNotExist as e:
        pass

    except Exception as e:
        EmailCampaignTemplate.objects.filter(id=campaign_id).update(error=f"Campaign failed: {e}")
        logger.exception(f"Campaign {campaign_id} failed: {e}")

    # except Exception as e:
    #     campaign = EmailCampaignTemplate.objects.filter(id=id).update(error=f"An error occurred on our end {e}")
    #     logger.info(f"Campaign error: {e}")
    #     traceback.format_exc()

    finally:

        disable_periodic_task(f'email_{campaign_id}')

        if imap_client:
            imap_client.logout() 
            # imap_client.close()
        
        if sent_count:
            EmailCampaignTemplate.objects.filter(id=campaign_id).update(sent_count=sent_count)