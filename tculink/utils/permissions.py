from django.db.models import Q
from django.utils import timezone

from db.models import Car, User, SharedAccess
from tculink.coordinators import get_permissions, get_supported_commands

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

def _get_base_access(vin_or_car: Car | str, user:User) -> tuple[Car|SharedAccess|None, bool]:
    try:
        if isinstance(vin_or_car, Car):
            if vin_or_car.owner == user:
                return vin_or_car, True
            vin_or_car = vin_or_car.vin
            raise Car.DoesNotExist
        else:
            car = Car.objects.get(vin=vin_or_car, owner=user)
            return car, True
    except Car.DoesNotExist:
        try:
            shared_car = SharedAccess.objects.get(car__vin=vin_or_car, user=user)
            now = timezone.now()
            if shared_car.access_start is not None and shared_car.access_start > now:
                return None, False
            if shared_car.access_end is not None and now > shared_car.access_end:
                return None, False
            if shared_car.admin_access:
                return shared_car, True
            return shared_car, True
        except SharedAccess.DoesNotExist:
            return None, False

def get_permissible_car(vin_or_car: Car | str, user: User) -> tuple[Car|None, SharedAccess|None]:
    shared_car, base_access = _get_base_access(vin_or_car, user)
    if not base_access:
        return None, None
    if isinstance(shared_car, Car): # owner
        return shared_car, None
    return shared_car.car, shared_car

def check_permission(vin_or_car: Car | str, user:User, permission: str) -> tuple[Car|None, SharedAccess|None,  bool]:
    shared_car, base_access = _get_base_access(vin_or_car, user)
    if not base_access:
        return None, None, False
    if isinstance(shared_car, Car): # owner or admin
        return shared_car, None, True
    return check_permission_shared_access(shared_car, permission)


def check_command_permission(vin_or_car: Car | str, user:User, command: int) -> tuple[Car | None, SharedAccess | None, bool]:
    shared_car, base_access = _get_base_access(vin_or_car, user)
    if not base_access:
        return None, None, False
    if isinstance(shared_car, Car): # owner or admin
        return shared_car, None, True
    return check_command_permission_shared_access(shared_car, command)


def allowed_commands_car(vin_or_car: Car | str, user:User) -> list[int]:
    shared_car, base_access = _get_base_access(vin_or_car, user)
    if not base_access:
        return []
    if isinstance(shared_car, Car):
        return get_supported_commands(shared_car.tcu_type)
    return allowed_commands_shared_access(shared_car)

def allowed_commands_shared_access(shared_car: SharedAccess) -> list[int]:
    now = timezone.now()
    if shared_car.access_start is not None and shared_car.access_start > now:
        return []
    if shared_car.access_end is not None and now > shared_car.access_end:
        return []
    if shared_car.admin_access:
        return get_supported_commands(shared_car.car.tcu_type)
    all_permissions = get_permissions(shared_car.car.tcu_type)
    return list(dict.fromkeys(
        cmd
        for p in all_permissions
        if p.code in shared_car.permissions
        for cmd in p.commands
    ))

def check_command_permission_shared_access(shared_car: SharedAccess, command: int) -> tuple[Car | None, SharedAccess | None, bool]:
    if isinstance(shared_car, Car):
        return shared_car, None, True
    now = timezone.now()
    if shared_car.access_start is not None and shared_car.access_start > now:
        return None, None, False
    if shared_car.access_end is not None and now > shared_car.access_end:
        return None, None, False
    if shared_car.admin_access:
        return shared_car.car, shared_car, True
    all_permissions = get_permissions(shared_car.car.tcu_type)
    allowed_permissions = [x.code for x in all_permissions if command in x.commands]
    return shared_car.car, shared_car, any(k in shared_car.permissions for k in allowed_permissions)

def check_permission_shared_access(shared_car: SharedAccess, permission: str) -> tuple[Car|None, SharedAccess|None,  bool]:
    now = timezone.now()
    if shared_car.access_start is not None and shared_car.access_start > now:
        return None, None, False
    if shared_car.access_end is not None and now > shared_car.access_end:
        return None, None, False
    if shared_car.admin_access:
        return shared_car.car, shared_car, True
    return shared_car.car, shared_car, permission in shared_car.permissions