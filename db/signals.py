from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.utils import timezone
from tculink.coordinators import CommonPermissions
from db.models import (Car, AlertHistory, EVInfo, TCUConfiguration, LocationInfo, SendToCarLocation,
                       CommandTimerSetting, CarTransferRequest, SharedAccess)

CAR_SERIALIZER = 'ui.serializers.CarSerializer'
ALERT_HISTORY_SERIALIZER = 'ui.serializers.AlertHistoryFullSerializer'

CAR_OBJECT = Car.__module__+'.'+Car.__name__
ALERT_HISTORY_OBJECT = AlertHistory.__module__ + '.' + AlertHistory.__name__

def get_shared_access_users(car: Car, permissions: list[str]) -> list[tuple[int, int]]:
    now = timezone.now()
    required = set(permissions)

    shares = (
        SharedAccess.objects
        .filter(car=car, user__isnull=False, access_start__lte=now)
        .filter(Q(access_end__isnull=True) | Q(access_end__gt=now))
        .values_list("user_id", "pk", "admin_access", "permissions")
    )

    return [
        (user_id, share_pk)
        for user_id, share_pk, admin_access, perms in shares
        if admin_access or required.issubset(perms or [])
    ]

def _notify_car_users(car: Car, permissions: list[str], object_type='car'):
    channel_layer = get_channel_layer()
    send = async_to_sync(channel_layer.group_send)

    def message(shared_access_id=None):
        return {
            'type': 'object_update',
            'object_type': object_type,
            'serializer': CAR_SERIALIZER,
            'object': CAR_OBJECT,
            'data': car.pk,
            'shared_access': shared_access_id,
        }

    send(f'notif_{car.owner_id}_user', message())

    for user_id, share_pk in get_shared_access_users(car, permissions):
        if user_id == car.owner_id:
            continue
        send(f'notif_{user_id}_user', message(share_pk))

@receiver(post_save, sender=Car)
def broadcast_car_update(sender, instance, created, **kwargs):
    _notify_car_users(instance, [])


@receiver(post_save, sender=CommandTimerSetting)
@receiver(pre_delete, sender=CommandTimerSetting)
def broadcast_car_timer_update(sender, instance, **kwargs):
    for car in Car.objects.filter(timer_commands=instance.id):
        _notify_car_users(car, [CommonPermissions.BASIC_COMMANDS])

@receiver(post_save, sender=EVInfo)
def broadcast_car_evinfo_update(sender, instance, created, **kwargs):
    if created:
        return

    try:
        car = Car.objects.get(ev_info_id=instance.id)
        _notify_car_users(car, [], 'ev_info')
    except Car.DoesNotExist:
        pass

@receiver(post_save, sender=TCUConfiguration)
def broadcast_car_tcuconf_update(sender, instance, created, **kwargs):
    if created:
        return

    try:
        car = Car.objects.get(tcu_configuration_id=instance.id)
        _notify_car_users(car, [], 'tcu_configuration')
    except Car.DoesNotExist:
        pass


@receiver(post_save, sender=LocationInfo)
def broadcast_car_locinfo_update(sender, instance, created, **kwargs):
    if created:
        return

    try:
        car = Car.objects.get(location_id=instance.id)
        _notify_car_users(car, [], 'location')
    except Car.DoesNotExist:
        pass

@receiver(post_save, sender=SendToCarLocation)
def broadcast_car_send_to_car_update(sender, instance, created, **kwargs):
    if created:
        return

    try:
        car = Car.objects.get(send_to_car_location_id=instance.id)
        _notify_car_users(car, [], 'send_to_car')
    except Car.DoesNotExist:
        pass

@receiver(post_save, sender=AlertHistory)
def broadcast_new_alert(sender, instance, created, **kwargs):
    if not created:
        return
    channel_layer = get_channel_layer()
    send = async_to_sync(channel_layer.group_send)

    user_ids = {instance.car.owner.id}
    user_ids.update([x[0] for x in get_shared_access_users(instance.car, [])])

    message = {
        'type': 'object_update',
        'object_type': 'alert',
        'serializer': ALERT_HISTORY_SERIALIZER,
        'object': ALERT_HISTORY_OBJECT,
        'data': instance.pk
    }
    for user_id in user_ids:
        send(f'notif_{user_id}_user', message)

@receiver(post_save, sender=SharedAccess)
@receiver(pre_delete, sender=SharedAccess)
def broadcast_shared_access(sender, instance, **kwargs):
    if 'created' in kwargs and kwargs['created']:
        transaction.on_commit(instance.send_owner_notification)
        return
    if instance.user is None:
        return

    channel_layer = get_channel_layer()
    async_to_sync(channel_layer.group_send)(
        f'notif_{instance.user.id}_user',
        {
            'type': 'object_update',
            'object_type': 'shared_access',
            'serializer': CAR_SERIALIZER,
            'object': CAR_OBJECT,
            'data': instance.car.pk,
            'shared_access': instance.pk
        }
    )

@receiver(post_save, sender=CarTransferRequest)
def send_car_transfer_email(sender, instance, created, **kwargs):
    if not created:
        return
    # After commit, so a rolled-back save sends no link
    transaction.on_commit(instance.send_link)