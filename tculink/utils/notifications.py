import asyncio
import logging
from uuid import uuid4

from aioapns import NotificationRequest, PushType, APNs
from asgiref.sync import sync_to_async, async_to_sync
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import translation
from pyfcm import FCMNotification, errors
from tculink.utils.permissions import get_shared_access_users
from api.models import TokenMetadata
from db.models import User

APNS_KEY_CONTENT = None
logger = logging.getLogger('notifications')

if settings.APNS_KEY:
    with open(settings.APNS_KEY, 'r') as key_file:
        APNS_KEY_CONTENT = key_file.read()

@sync_to_async
def get_evinfo(car):
    return car.ev_info

@sync_to_async
def get_location(car):
    return car.location

@sync_to_async
def get_car_owner_info(car):
    return car.owner

@sync_to_async
def get_shared_users(car,):
    ids = [
        user_id for user_id, _share_pk in get_shared_access_users(car, [])
        if user_id != car.owner_id
    ]
    return list(User.objects.filter(pk__in=ids))

@sync_to_async
def get_push_tokens(user):
    tokens = TokenMetadata.objects.filter(user=user).order_by("-created_at")
    apns_tokens = {}
    fcm_tokens = {}
    for token in tokens:
        if (token.device_type == 'apple' and len(token.push_notification_key) > 20
                and token.push_notification_key not in apns_tokens):
            apns_tokens[token.push_notification_key] = token.lang
        if (token.device_type == 'fcm' and len(token.push_notification_key) > 20
                and token.push_notification_key not in fcm_tokens):
            fcm_tokens[token.push_notification_key] = token.lang

    return {
        "apns": apns_tokens,
        "fcm": fcm_tokens
    }

def translate_msg(lang, msg):
    with translation.override(lang):
        return translation.gettext(msg)

async def notify_user(car, user, ev_info, location, alert_message, subject):
    try:
        await send_email_for_user(car, user, ev_info, location, alert_message, subject)
        await send_push_notification_for_user(car, user, alert_message, subject)
    except Exception as e:
        logger.exception("Alert notification failed for user %s", user.pk)
        logger.exception(e)

async def send_vehicle_alert_notification(car, alert_message, subject):
    car_owner = await get_car_owner_info(car)
    ev_info = await get_evinfo(car)
    location = await get_location(car)
    # first owner
    await notify_user(car, car_owner, ev_info, location, alert_message, subject)

    # then shared users
    shared_users = await get_shared_users(car)
    if shared_users:
        await asyncio.gather(*(
            notify_user(car, u, ev_info, location, alert_message, subject)
            for u in shared_users
        ))

@async_to_sync
async def send_vehicle_alert_notification_sync(car, alert_message, subject):
    await send_vehicle_alert_notification(car, alert_message, subject)

async def send_email_for_user(car, user, ev_info, location, alert_message, subject):
    if not user.email_notifications:
        return

    text_content = render_to_string(
        "emails/vehicle_alert.txt",
        context={
            "alert": alert_message,
            "vehicle": car.nickname,
            "range_acon": ev_info.range_acon,
            "range_acoff": ev_info.range_acoff,
            "soc": ev_info.soc,
            "pluggedin": "yes" if ev_info.plugged_in else "no",
            "athome": "yes" if location.home else "no",
            "imperial": user.units_imperial
        },
    )

    send_mail(
        f"{subject} - OpenCARWINGS",
        text_content,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=True
    )



"""
Send Push notification messages via Apple APNS and other possible channels
"""
async def send_push_notification_for_user(car, user, message, subject):
    tokens = await get_push_tokens(user)
    apns_client = None
    fcm_client = None

    if settings.FCM_SERVICE_FILE:
        fcm_client = FCMNotification(service_account_file=settings.FCM_SERVICE_FILE, project_id=settings.FCM_PROJECT_ID)

    if settings.APNS_CERT:
        apns_client = APNs(
            client_cert=settings.APNS_KEY,
            use_sandbox=False,
        )
    if APNS_KEY_CONTENT:
        apns_client = APNs(
            key=APNS_KEY_CONTENT,
            key_id=settings.APNS_KEY_ID,
            team_id=settings.APNS_TEAM_ID,
            topic=settings.APNS_BUNDLE_ID,  # Bundle ID
            use_sandbox=settings.APNS_USE_SANDBOX,
        )

    if apns_client is not None:
        for apns_token, lang in tokens["apns"].items():
            try:
                request = NotificationRequest(
                    device_token=apns_token,
                    message={
                        "aps": {
                            "alert": {
                                "title": translate_msg(lang, subject),
                                "subtitle": car.nickname,
                                "body": translate_msg(lang, message),
                            },
                            "sound": "default"
                        }
                    },
                    notification_id=str(uuid4()),  # optional
                    time_to_live=3,  # optional
                    push_type=PushType.ALERT,  # optional
                )
                asyncio.get_running_loop().create_task(apns_client.send_notification(request))
            except Exception as e:
                logger.exception(e)

    if fcm_client is not None:
        for fcm_token, lang in tokens["fcm"].items():
            try:
                result = fcm_client.notify(fcm_token=fcm_token, notification_title= f"{car.nickname}: {translate_msg(lang, subject)}",
                                    notification_body=translate_msg(lang, message))
                logger.debug(result)
            except errors.FCMNotRegisteredError:
                pass
            except Exception as e:
                logger.exception(e)

