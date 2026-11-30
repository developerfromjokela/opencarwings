import json
import re
import smtplib
from datetime import timedelta
from secrets import token_hex
from urllib.parse import urljoin

import pyotp
from django.conf import settings
from django.contrib.auth.hashers import make_password, check_password
from django.contrib.auth.models import AbstractUser, UserManager
from django.core import validators
from django.core.mail import send_mail
from django.db import models, transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext
from rest_framework.authtoken.models import Token

from api.utils import OTPNotEnabledError
from db import CommandPinError
from tculink.coordinators import COORDINATORS, Command

PIN_LOCKOUT_DURATION = timedelta(minutes=15)
MAX_INVALID_PIN_ATTEMPTS = 5

if hasattr(settings, 'PIN_LOCKOUT_DURATION'):
    PIN_LOCKOUT_DURATION = settings.PIN_LOCKOUT_DURATION
if hasattr(settings, 'MAX_INVALID_PIN_ATTEMPTS'):
    MAX_INVALID_PIN_ATTEMPTS = settings.MAX_INVALID_PIN_ATTEMPTS

ALERT_TYPES = (
    (1, _('Charge stop')),
    (2, _('Charge start')),
    (3, _('Charge cable reminder')),
    (4, _('A/C on')),
    (5, _('A/C off')),
    (6, _('Configuration read')),
    (7, _('A/C auto off')),
    (8, _("Quick charge stop")),
    (9, _('Battery heater start')),
    (10, _('Battery heater stop')),
    (11, _('Charge start') + ' 80%'),
    (12, _('Door unlock')),
    (13, _('Door lock')),
    (14, _('Horn & Light')),
    (15, _('Stop Horn & Light')),
    (16, _('Remote Start')),
    (17, _('Remote Stop')),
    (18, _('Configuration Updated')),
    (19, _('Received new data')),
    (20, _('Burglar alert')),
    (21, _('Tow Notification')),
    (22, _('End Battery Lease Contract')),
    (92, _('TCU Configuration error')),
    (93, _('Remote Start/Stop error')),
    (94, _('Horn & Light error')),
    (95, _('Door Lock/Unlock error')),
    (96, _('Charge error')),
    (97, _('A/C error')),
    (98, _('Command timeout')),
    (99, _('Error'))
)

COMMAND_TYPES = (
    (Command.NO_COMMAND, _('No command')),
    (Command.REFRESH_DATA, _('Refresh data')),
    (Command.CHARGE_START, _('Charge start')),
    (Command.CHARGE_START_80, _('Charge start')+' 80%'),
    (Command.AC_ON, _('A/C on')),
    (Command.AC_OFF, _('A/C off')),
    (Command.READ_CONFIGURATION, _('Read configuration')),
    (Command.DOOR_UNLOCK, _('Door unlock')),
    (Command.DOOR_LOCK, _('Door lock')),
    (Command.HORN, _('Horn')),
    (Command.LIGHTS, _('Lights')),
    (Command.HORN_AND_LIGHTS, _('Horn & Lights')),
    (Command.STOP_HORN_LIGHTS, _('Stop Horn & light')),
    (Command.REMOTE_START, _('Remote Start')),
    (Command.REMOTE_STOP, _('Remote Stop')),
    (Command.CONFIGURATION_REQUEST, _("Configuration Request")),
    (Command.END_BATTERY_LEASE, _('End Battery Lease Contract'))
)

SENSITIVE_COMMANDS = [
    Command.DOOR_UNLOCK,
    Command.DOOR_LOCK,
    Command.HORN,
    Command.LIGHTS,Command.HORN_AND_LIGHTS,
    Command.STOP_HORN_LIGHTS,
    Command.REMOTE_START,
    Command.REMOTE_STOP,
    Command.END_BATTERY_LEASE
]

COMMAND_RESULTS = (
    (-1, _('Waiting')),
    (0, _('Success')),
    (1, _('Error')),
    (2, _('Timeout')),
    (3, _('Await response'))
)

CAR_GEAR = (
    (0, _("Park")),
    (1, _("Drive")),
    (2, _("Reverse"))
)

PERIODIC_REFRESH = (
    (0, _("Never")),
    (30, _("Every 30 minutes")),
    (45, _("Every 45 minutes")),
    (60, _("Every hour")),
    (180, _("Every three hours")),
    (720, _("Every 12 hours")),
    (1440, _("Every day"))
)

PERIODIC_REFRESH_ACTIVE = (
    (0, _("Never")),
    (5, _("Every 5 minutes")),
    (10, _("Every 10 minutes")),
    (15, _("Every 15 minutes")),
    (30, _("Every 30 minutes")),
    (45, _("Every 45 minutes")),
    (60, _("Every hour")),
    (180, _("Every three hours")),
    (720, _("Every 12 hours")),
    (1440, _("Every day"))
)

CAR_COLOR = (
    ("l_coulisred", "LEAF Coulis Red"),
    ("l_deepblue", "LEAF Deep Blue"),
    ("l_forgedbronze", "LEAF Forged Bronze"),
    ("l_gunmetallic", "LEAF Gun Metallic"),
    ("l_pearlwhite", "LEAF Pearl White"),
    ("l2_pearlwhite", "LEAF ZE1 Pearl White"),
    ("l2_gunmetallic", "LEAF ZE1 Gun Metallic"),
    ("l2_jadefrostmetallic", "LEAF ZE1 Jade Frost Metallic"),
    ("l2_superblack", "LEAF ZE1 Super Black"),
    ("l2_vividblue", "LEAF ZE1 Vidid Blue"),
    ("l_planetblue", "LEAF Planet Blue"),
    ("l_superblack", "LEAF Super Black"),
    ("env200_white", "e-NV200 White"),
)

CHARGE_TYPES = (
    (1, _("Slow charge")),
    (2, _("Quick charge")),
)

PROBE_CONFIG_RESULTS = (
    (-1, _('No command')),
    (0, _("Pending")),
    (1, _("Success")),
    (2, _("Failure")),
    (3, _("Rejected")),
)

TIMER_TYPE = (
    (0, "One-time"),
    (1, "Repeating")
)

coordinator_keys = list(COORDINATORS.keys())
TCU_TYPE = (
    (coordinator_keys[0], _("Continental 2012-2015")),
    (coordinator_keys[1], _("Ficosa 2016-2019")),
    (coordinator_keys[2], _("Ficosa Renault")),
)

@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_auth_token(sender, instance=None, created=False, **kwargs):
    if created:
        Token.objects.create(user=instance)

class CARWINGSUsernameValidator(validators.RegexValidator):
    regex = r"^[A-Za-z0-9\-_\.]+\Z"
    message = _(
        "Enter a valid username. This value may contain only unaccented lowercase a-z "
        "and uppercase A-Z letters, numbers, and /./-/_ characters."
    )
    flags = re.ASCII

class CARWINGSPasswordValidator(validators.RegexValidator):
    regex = r"^[A-Za-z0-9\-_=+@#?!]+\Z"
    message = _(
        "Enter a valid TCU Password. This value may contain only unaccented lowercase a-z "
        "and uppercase A-Z letters, numbers, and /=/-/_/+/@/#/?/! characters."
    )
    flags = re.ASCII

class EmailOrUsernameUserManager(UserManager):
    def get_by_natural_key(self, username):
        case_insensitive_field = self.model.USERNAME_FIELD + "__iexact"
        try:
            return self.get(
                Q(**{case_insensitive_field: username}) | Q(email__iexact=username)
            )
        except self.model.MultipleObjectsReturned:
            raise self.model.DoesNotExist

# Username: only AA-ZZ aa-zz 0-9 - _ .
# password: only AA-ZZ aa-zz 0-9 - _ = + @ # ? !
class User(AbstractUser):
    objects = EmailOrUsernameUserManager()
    username_validator = CARWINGSUsernameValidator()
    tcu_pass_validator = CARWINGSPasswordValidator()
    tcu_pass_hash = models.CharField(max_length=16, validators=[tcu_pass_validator])
    timezone = models.CharField(default="UTC", max_length=32)
    username = models.CharField(
        _("username"),
        max_length=16,
        unique=True,
        help_text=_(
            "Required. 16 characters or fewer. Letters, digits and /./-/_ only."
        ),
        validators=[username_validator],
        error_messages={
            "unique": _("A user with that username already exists."),
        },
    )
    email_notifications = models.BooleanField(default=True)
    units_imperial = models.BooleanField(default=False)
    otp_key = models.CharField(max_length=40, blank=True, null=True, default=None)
    otp_recovery = models.CharField(max_length=32, blank=True, null=True, default=None)
    cmd_pin_hash = models.TextField(blank=True, null=True, default=None)
    invalid_pin_count = models.PositiveIntegerField(default=0)
    invalid_pin_timestamp = models.DateTimeField(blank=True, null=True, default=None)

    def is_2fa_enabled(self):
        return self.otp_key is not None and len(self.otp_key) > 0

    def verify_otp(self, code, no_exception=False):
        if not self.is_2fa_enabled():
            if no_exception:
                return True
            raise OTPNotEnabledError()
        totp = pyotp.TOTP(self.otp_key)
        return totp.verify(code)

    def set_command_pin(self, code: str):
        self.cmd_pin_hash = make_password(code)

    def is_command_pin_set(self) -> bool:
        return self.cmd_pin_hash is not None and len(self.cmd_pin_hash) > 0

    def get_is_command_pin_set(self) -> bool:
        return self.is_command_pin_set()

    def get_is_2fa_enabled(self) -> bool:
        return self.is_2fa_enabled()

    def verify_command_pin(self, code: str) -> bool:
        if len(code) != 4:
            return False
        save_state = False

        if self.invalid_pin_count >= MAX_INVALID_PIN_ATTEMPTS:
            pin_block_end_ts = self.invalid_pin_timestamp + PIN_LOCKOUT_DURATION
            if timezone.now() < pin_block_end_ts:
                raise CommandPinError(
                    gettext(
                        "Too many invalid PIN attempts, please try again later in {min} minutes"
                    ).format(min=int(PIN_LOCKOUT_DURATION.total_seconds() // 60))
                )
            self.invalid_pin_count = 0
            self.invalid_pin_timestamp = None
            save_state = True

        check_result = check_password(code, self.cmd_pin_hash)
        if not check_result:
            self.invalid_pin_count += 1
            self.invalid_pin_timestamp = timezone.now()
            save_state = True
        elif self.invalid_pin_count > 0:
            self.invalid_pin_count = 0
            self.invalid_pin_timestamp = None
            save_state = True

        if save_state:
            self.save(update_fields=["invalid_pin_count", "invalid_pin_timestamp"])
        return check_result




class TCUConfiguration(models.Model):
    dial_code = models.CharField(max_length=10, default=None, null=True, blank=True)
    apn = models.CharField(max_length=48, default=None, null=True, blank=True)
    apn_user = models.CharField(max_length=32, default=None, null=True, blank=True)
    apn_password = models.CharField(max_length=32, default=None, null=True, blank=True)
    dns1 = models.CharField(max_length=32, default=None, null=True, blank=True)
    dns2 = models.CharField(max_length=32, default=None, null=True, blank=True)
    server_url = models.CharField(max_length=128, default=None, null=True, blank=True)
    proxy_url = models.CharField(max_length=128, default=None, null=True, blank=True)
    connection_type = models.CharField(max_length=3, default=None, null=True, blank=True)
    ficosa_config = models.JSONField(default=dict)
    last_updated = models.DateTimeField(null=True, default=None, blank=True)

class LocationInfo(models.Model):
    lat = models.DecimalField(max_digits=20, decimal_places=10, null=True, default=None, blank=True)
    lon = models.DecimalField(max_digits=20, decimal_places=10, null=True, default=None, blank=True)
    home = models.BooleanField(default=False)
    last_updated = models.DateTimeField(null=True, default=None, blank=True)

class SendToCarLocation(models.Model):
    lat = models.DecimalField(max_digits=20, decimal_places=10)
    lon = models.DecimalField(max_digits=20, decimal_places=10)
    name = models.CharField(max_length=32)
    created_at = models.DateTimeField(default=timezone.now)

class RoutePlan(models.Model):
    name = models.CharField(max_length=31)
    created_at = models.DateTimeField(default=timezone.now)
    #start
    start_name = models.CharField(max_length=30)
    start_lat = models.DecimalField(max_digits=20, decimal_places=10)
    start_lon = models.DecimalField(max_digits=20, decimal_places=10)
    #finish
    finish_name = models.CharField(max_length=30)
    finish_lat = models.DecimalField(max_digits=20, decimal_places=10)
    finish_lon = models.DecimalField(max_digits=20, decimal_places=10)
    # waypoint 1
    point1_name = models.CharField(max_length=30, blank=True, null=True)
    point1_lat = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    point1_lon = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    # waypoint 2
    point2_name = models.CharField(max_length=30, blank=True, null=True)
    point2_lat = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    point2_lon = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    # waypoint 3
    point3_name = models.CharField(max_length=30, blank=True, null=True)
    point3_lat = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    point3_lon = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    # waypoint 4
    point4_name = models.CharField(max_length=30, blank=True, null=True)
    point4_lat = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    point4_lon = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    # waypoint 5
    point5_name = models.CharField(max_length=30, blank=True, null=True)
    point5_lat = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    point5_lon = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)


class EVInfo(models.Model):
    range_acon = models.IntegerField(default=0, null=True, blank=True)
    range_acoff = models.IntegerField(default=0, null=True, blank=True)
    plugged_in = models.BooleanField(default=False)
    power_available = models.BooleanField(default=False)
    charging = models.BooleanField(default=False)
    charge_finish = models.BooleanField(default=False)
    charging_interrupted = models.BooleanField(default=False)
    quick_charging = models.BooleanField(default=False)
    ac_status = models.BooleanField(default=False)
    charge_bars = models.IntegerField(default=0)
    car_running = models.BooleanField(default=False)
    car_gear = models.IntegerField(default=0, choices=CAR_GEAR)
    eco_mode = models.BooleanField(default=False)
    soh = models.IntegerField(default=0)
    soc = models.FloatField(default=0)
    soc_display = models.FloatField(default=0)
    wh_content = models.FloatField(default=0)
    cap_bars = models.IntegerField(default=0)
    gids = models.IntegerField(default=0)
    counter = models.IntegerField(default=0)
    max_gids = models.IntegerField(default=0)
    full_chg_time = models.IntegerField(default=0)
    limit_chg_time = models.IntegerField(default=0)
    obc_6kw = models.IntegerField(default=0)
    param21 = models.IntegerField(default=0)
    cabin_temp = models.FloatField(default=0)
    force_soc_display = models.BooleanField(default=False)
    lease_contract = models.BooleanField(default=False)
    obc_6kw_avail = models.BooleanField(default=False)
    batt_heater_avail = models.BooleanField(default=False)
    batt_heater_status = models.BooleanField(default=False)
    last_updated = models.DateTimeField(null=True, default=None, blank=True)
    # Timestamp (UTC) when A/C was last started. Cleared when A/C is turned off.
    ac_last_started = models.DateTimeField(null=True, default=None, blank=True)

    def save(self, *args, **kwargs):
        # Track when A/C transitions from off to on, and clear when turned off.
        if self.pk:
            try:
                old = EVInfo.objects.get(pk=self.pk)
                if old.ac_status != self.ac_status:
                    if self.ac_status:
                        self.ac_last_started = timezone.now()
                    else:
                        self.ac_last_started = None
            except EVInfo.DoesNotExist:
                pass
        super().save(*args, **kwargs)

class AlertHistory(models.Model):
    type = models.IntegerField(choices=ALERT_TYPES)
    timestamp = models.DateTimeField(default=timezone.now)
    command_id = models.IntegerField(default=None, null=True)
    additional_data = models.TextField(null=True, default=None)
    car = models.ForeignKey('Car', on_delete=models.CASCADE)

    class Meta:
        indexes = [
            models.Index(fields=["type", "command_id", "timestamp", "car"])
        ]

class CommandTimerSetting(models.Model):
    enabled = models.BooleanField(default=False)
    name = models.CharField(max_length=32)
    timer_type = models.IntegerField(choices=TIMER_TYPE, default=0)
    command_type = models.IntegerField(choices=COMMAND_TYPES, default=0)
    last_command_result = models.IntegerField(default=-1, choices=COMMAND_RESULTS)
    last_command_execution = models.DateTimeField(null=True, default=None, blank=True)
    weekday_mon = models.BooleanField(default=False)
    weekday_tue = models.BooleanField(default=False)
    weekday_wed = models.BooleanField(default=False)
    weekday_thu = models.BooleanField(default=False)
    weekday_fri = models.BooleanField(default=False)
    weekday_sat = models.BooleanField(default=False)
    weekday_sun = models.BooleanField(default=False)
    time = models.TimeField()
    date = models.DateField(null=True, blank=True)

class VehicleHealthInfo(models.Model):
    # DTC
    dtc_timestamp = models.DateTimeField(default=None, null=True, blank=True)
    dtc_short = models.JSONField(null=True, default=None)
    dtc_long = models.JSONField(null=True, default=None)
    # TPMS
    tpms_light = models.BooleanField(default=False)
    tpms_fr = models.IntegerField(default=0)
    tpms_fl = models.IntegerField(default=0)
    tpms_rr = models.IntegerField(default=0)
    tpms_rl = models.IntegerField(default=0)
    # Maintenance
    maintenance_alert = models.BooleanField(default=False)
    mileage = models.FloatField(default=0)
    last_updated = models.DateTimeField(null=True, default=None, blank=True)

def generate_transfer_code():
    return token_hex(16)

def default_transfer_expiration():
    return timezone.now() + timedelta(days=7)

class CarTransferRequest(models.Model):
    request_created = models.DateTimeField(_("created"), auto_now_add=True)
    expiration_time = models.DateTimeField(_("expires"), null=True, default=default_transfer_expiration, blank=True)
    car = models.ForeignKey('Car', verbose_name=_("car"), on_delete=models.CASCADE)
    transfer_code = models.CharField(_("transfer code"), max_length=32, default=generate_transfer_code)
    recipient_email = models.EmailField(_("recipient email"), help_text=_("The transfer link is sent to this address. Only an account with this email can claim the car."), blank=True)
    keep_history = models.BooleanField(_("keep history"), default=False, help_text=_("Keep the previous owner's alerts, trips, charges, vehicle data, saved locations, routes and timers on the car."))
    previous_owner = models.ForeignKey('User', verbose_name=_("previous owner"), null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    def __str__(self):
        return _("%(car)s to %(email)s") % {'car': self.car, 'email': self.recipient_email}

    @classmethod
    def active(cls):
        return cls.objects.filter(Q(expiration_time__isnull=True) | Q(expiration_time__gt=timezone.now()))

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.previous_owner_id = self.car.owner_id
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('car_transfer', args=[self.transfer_code])

    def send_link(self):
        """Email the claim link to the recipient. Returns (link, sent)."""
        link = urljoin(settings.SITE_URL, self.get_absolute_url())
        if not self.recipient_email or len(self.recipient_email) < 1: # skip if no email
            return link, True
        body = render_to_string('emails/car_transfer.txt', {
            'from_user': self.car.owner.username, 'car': self.car, 'email': self.recipient_email,
            'link': link, 'expires': self.expiration_time,
        })
        subject = _('%(user)s is transferring a car to you') % {'user': self.car.owner.username}
        try:
            send_mail(f'{subject} - OpenCARWINGS', body, settings.DEFAULT_FROM_EMAIL, [self.recipient_email])
        except (smtplib.SMTPException, OSError):
            return link, False
        return link, True

    def can_be_claimed_by(self, user):
        return not self.recipient_email or (bool(self.recipient_email) and user.email.lower() == self.recipient_email.lower() and self.car.owner_id != user.id)

    @transaction.atomic
    def claim(self, user):
        car = self.car
        car.owner = user
        SharedAccess.objects.filter(car=car).delete() # delete all shared access before becoming owner
        if not self.keep_history:
            for model in (AlertHistory, CRMLatest, CRMLifetime, CRMExcessiveAirconRecord, CRMExcessiveIdlingRecord,
                          CRMMonthlyRecord, CRMMSNRecord, CRMChargeRecord, CRMChargeHistoryRecord,
                          CRMABSHistoryRecord, CRMDistanceRecord, CRMTroubleRecord, CRMTripRecord):
                model.objects.filter(car=car).delete()
            for dot in DOTFile.objects.filter(car=car):
                dot.file.delete(save=False)
                dot.delete()
            car.abrp_token = None
            car.send_to_car_location.all().delete()
            car.route_plans.all().delete()
            car.timer_commands.all().delete()
            car.favorite_channels = {}
            car.custom_channels = {}
        car.save()
        self.delete()

class Car(models.Model):
    vin = models.CharField(max_length=18, unique=True)
    nickname = models.CharField(max_length=64, default="LEAF")
    sms_config = models.JSONField()
    color = models.TextField(choices=CAR_COLOR, default="l_planetblue")
    vehicle_code1 = models.IntegerField(default=0)
    vehicle_code2 = models.IntegerField(default=0)
    vehicle_code3 = models.IntegerField(default=0)
    vehicle_code4 = models.IntegerField(default=0)
    tcu_model = models.CharField(max_length=32, null=True, default=None)
    tcu_serial = models.CharField(max_length=32, null=True, default=None)
    iccid = models.CharField(max_length=32, null=True, default=None)
    tcu_ver = models.CharField(max_length=32, null=True, default=None, blank=True)
    tcu_user = models.CharField(max_length=16, null=True, default=None, blank=True)
    tcu_pass = models.CharField(max_length=16, null=True, default=None, blank=True)
    disable_auth = models.BooleanField(default=True)
    last_connection = models.DateTimeField(null=True, default=None, blank=True)
    tcu_configuration = models.OneToOneField(TCUConfiguration, on_delete=models.CASCADE)
    location = models.OneToOneField(LocationInfo, on_delete=models.CASCADE)
    ev_info = models.OneToOneField(EVInfo, on_delete=models.CASCADE)
    veh_health = models.OneToOneField(VehicleHealthInfo, on_delete=models.CASCADE, null=True, blank=True)
    periodic_refresh = models.IntegerField(default=0, choices=PERIODIC_REFRESH)
    periodic_refresh_running = models.IntegerField(default=0, choices=PERIODIC_REFRESH_ACTIVE)
    # Command handle
    command_id = models.IntegerField(default=-1)
    command_result = models.IntegerField(default=-1, choices=COMMAND_RESULTS)
    command_requested = models.BooleanField(default=False)
    command_payload = models.JSONField(null=True, default=None, blank=True)
    command_type = models.IntegerField(choices=COMMAND_TYPES, default=0)
    command_request_time = models.DateTimeField(null=True, default=None, blank=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    timer_commands = models.ManyToManyField(CommandTimerSetting, blank=True)
    # CarWings navi
    send_to_car_location = models.ManyToManyField(SendToCarLocation, blank=True)
    route_plans = models.ManyToManyField(RoutePlan, blank=True)
    carrier = models.CharField(max_length=64, null=True, default=None, blank=True)
    signal_level = models.IntegerField(default=-1)
    odometer = models.IntegerField(default=-1)
    navi_version = models.CharField(max_length=64, null=True, default=None, blank=True)
    map_version = models.CharField(max_length=64, null=True, default=None, blank=True)
    tcu_version = models.CharField(max_length=64, null=True, default=None, blank=True)
    favorite_channels = models.JSONField(default=dict)
    custom_channels = models.JSONField(default=dict)
    # Ficosa
    hmac_key = models.CharField(max_length=32, default="", blank=True)
    tcu_type = models.CharField(max_length=32, default='continental2012', choices=TCU_TYPE)
    # 3rd party
    abrp_token = models.CharField(max_length=64, null=True, default=None, blank=True)
    def __str__(self):
        return self.vin

# Probe config
class ProbeConfig(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    config_id = models.IntegerField(default=-1)
    pending_change = models.BooleanField(default=False)
    change_result = models.IntegerField(default=-1, choices=PROBE_CONFIG_RESULTS)
    new_config_id = models.IntegerField(default=-1)

# Probe data

## Probe CRM
class CRMLatest(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    phone_contacts = models.IntegerField(default=0)
    navi_points_saved = models.IntegerField(default=0)
    odometer = models.IntegerField(default=0)
    last_updated = models.DateTimeField(null=True, default=None, blank=True)

class CRMLifetime(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    aircon_usage = models.BigIntegerField(default=0)
    headlight_on_time = models.BigIntegerField(default=0)
    average_speed = models.FloatField(default=0)
    regen = models.BigIntegerField(default=0)
    consumption = models.BigIntegerField(default=0)
    running_time = models.BigIntegerField(default=0)
    mileage = models.FloatField(default=0)
    last_updated = models.DateTimeField(null=True, default=None, blank=True)

class CRMExcessiveAirconRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    start = models.DateTimeField()
    consumption = models.BigIntegerField(default=0)

class CRMExcessiveIdlingRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    start = models.DateTimeField()
    duration = models.BigIntegerField(default=0)

class CRMMonthlyRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    start = models.DateTimeField()
    end = models.DateTimeField()
    distance = models.FloatField(default=0)
    drive_time = models.BigIntegerField(default=0)
    average_speed = models.FloatField(default=0)
    p_range_freq = models.BigIntegerField(default=0)
    r_range_freq = models.BigIntegerField(default=0)
    n_range_freq = models.BigIntegerField(default=0)
    b_range_freq = models.BigIntegerField(default=0)
    trip_count = models.IntegerField(default=0)
    braking_speeds = models.JSONField(default=list)
    start_stop_distances = models.JSONField(default=list)
    regen_total_wh = models.BigIntegerField(default=0)
    consumed_total_wh = models.BigIntegerField(default=0)
    average_accel = models.FloatField(default=0)
    switch_usage_parked = models.JSONField(default=list)
    switch_usage_driving = models.JSONField(default=list)

class CRMMSNRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    timestamp = models.DateTimeField()
    data = models.JSONField()

class CRMChargeRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    charge_count = models.IntegerField(default=0)
    charge_type = models.IntegerField(default=0, choices=CHARGE_TYPES)
    charger_position_latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    charger_position_longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)

class CRMChargeHistoryRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    charge_bars_start = models.IntegerField(default=0)
    charge_bars_end = models.IntegerField(default=0)
    gids_start = models.IntegerField(default=0)
    gids_end = models.IntegerField(default=0)
    power_consumption = models.IntegerField(default=0)
    charging_type = models.IntegerField(default=0, choices=CHARGE_TYPES)
    latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    #temp st
    batt_avg_temp_start = models.IntegerField(default=0)
    batt_max_temp_start = models.IntegerField(default=0)
    batt_min_temp_start = models.IntegerField(default=0)
    #temp end
    batt_avg_temp_end = models.IntegerField(default=0)
    batt_max_temp_end = models.IntegerField(default=0)
    batt_min_temp_end = models.IntegerField(default=0)
    #cellvolt
    batt_avg_cell_volt_start = models.IntegerField(default=0)
    batt_max_cell_volt_start = models.IntegerField(default=0)
    batt_min_cell_volt_start = models.IntegerField(default=0)
    current_accumulation_start = models.IntegerField(default=0)
    charges_while_ignoff = models.IntegerField(default=0)

class CRMABSHistoryRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    timestamp = models.DateTimeField()
    operation_time = models.IntegerField(default=0)
    vehicle_speed_start = models.FloatField(default=0)
    vehicle_speed_end = models.FloatField(default=0)
    latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    road_type = models.IntegerField(default=0)
    direction = models.FloatField(default=0)

class CRMDistanceRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    timestamp = models.DateTimeField()
    consumed_wh = models.IntegerField(default=0)
    regenerated_wh = models.IntegerField(default=0)
    latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    road_type = models.IntegerField(default=0)

class CRMTroubleRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

class CRMTripRecord(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    start_ts = models.DateTimeField()
    end_ts = models.DateTimeField()
    start_latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    start_longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    end_latitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    end_longitude = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    distance = models.FloatField(default=0)
    sudden_accelerations = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    sudden_decelerations = models.DecimalField(default=0, decimal_places=15, max_digits=32)
    highway_optimal_speed_time = models.BigIntegerField(default=0)
    aircon_usage = models.BigIntegerField(default=0)
    highway_driving_time = models.BigIntegerField(default=0)
    idling_time = models.BigIntegerField(default=0)
    average_speed = models.FloatField(default=0)
    outside_temp_start = models.FloatField(default=0)
    outside_temp_end = models.FloatField(default=0)
    trip_time = models.BigIntegerField(default=0)
    # energy
    regen = models.BigIntegerField(default=0)
    aircon_consumption = models.BigIntegerField(default=0)
    auxiliary_consumption = models.BigIntegerField(default=0)
    motor_consumption = models.BigIntegerField(default=0)
    idle_consumption = models.BigIntegerField(default=0)
    eco_tree_count = models.BigIntegerField(default=0)
    # accelerator work
    sudden_start_consumption = models.BigIntegerField(default=0)
    sudden_start_time = models.BigIntegerField(default=0)
    sudden_acceleration_consumption = models.BigIntegerField(default=0)
    sudden_acceleration_time = models.BigIntegerField(default=0)
    non_eco_deceleration_consumption = models.BigIntegerField(default=0)
    non_eco_deceleration_time = models.BigIntegerField(default=0)
    # records
    sudden_starts_list = models.JSONField(default=list)
    sudden_accelerations_list = models.JSONField(default=list)
    non_eco_decelerations_list = models.JSONField(default=list)
    non_constant_speeds = models.JSONField(default=list)
    # battery info
    batt_temp_start = models.FloatField(default=0)
    batt_temp_end = models.FloatField(default=0)
    soh_start = models.BigIntegerField(default=0)
    soh_end = models.BigIntegerField(default=0)
    wh_energy_start = models.FloatField(default=0)
    wh_energy_end = models.FloatField(default=0)
    # battery degradation analysis 1
    bda_energy_content_start = models.FloatField(default=0)
    bda_energy_content_end = models.FloatField(default=0)
    bda_avg_temp_start = models.FloatField(default=0)
    bda_max_temp_start = models.FloatField(default=0)
    bda_min_temp_start = models.FloatField(default=0)
    bda_avg_temp_end = models.FloatField(default=0)
    bda_max_temp_end = models.FloatField(default=0)
    bda_min_temp_end = models.FloatField(default=0)
    bda_avg_cell_volt_start = models.FloatField(default=0)
    bda_max_cell_volt_start = models.FloatField(default=0)
    bda_min_cell_volt_start = models.FloatField(default=0)
    bda_regen_end = models.FloatField(default=0)
    bda_number_qc_charges = models.BigIntegerField(default=0)
    bda_number_ac_charges = models.BigIntegerField(default=0)
    bda_soc_end = models.BigIntegerField(default=0)
    bda_resistance_end = models.BigIntegerField(default=0)
    # battery degradation analysis 2
    bda2_capacity_bars_end = models.BigIntegerField(default=0)
    bda2_soc_end = models.BigIntegerField(default=0)
    # TPMS
    tpms_fr = models.IntegerField(default=0)
    tpms_fl = models.IntegerField(default=0)
    tpms_rr = models.IntegerField(default=0)
    tpms_rl = models.IntegerField(default=0)
    # other
    headlight_on_time = models.BigIntegerField(default=0)
    average_acceleration = models.FloatField(default=0)
    start_odometer = models.BigIntegerField(default=0)
    max_speed = models.FloatField(default=0)
    used_preheating = models.BooleanField(default=False)

    def get_non_constant_speeds_array(self):
        try:
            return list(json.loads(self.non_constant_speeds))
        except Exception:
            return []

    def get_non_eco_decelerations_array(self):
        try:
            return list(json.loads(self.non_eco_decelerations_list))
        except Exception:
            return []

    def get_sudden_accelerations_array(self):
        try:
            return list(json.loads(self.sudden_accelerations_list))
        except Exception:
            return []

    def get_sudden_starts_array(self):
        try:
            return list(json.loads(self.sudden_starts_list))
        except Exception:
            return []


## Probe DOT

class DOTFile(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    capture_ts = models.DateTimeField(null=True, default=None, blank=True)
    upload_ts = models.DateTimeField(default=timezone.now)
    file = models.FileField(upload_to="probe/dotfiles/%Y/%m/%d/")

## Shared access

class SharedAccess(models.Model):
    car = models.ForeignKey(Car, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, default=None)
    access_start = models.DateTimeField(default=timezone.now)
    access_end = models.DateTimeField(default=None, null=True, blank=True)
    admin_access = models.BooleanField(_("Admin access"), default=False)
    permissions = models.JSONField(_("Permissions"), default=list)
    transfer_code = models.CharField(_("transfer code"), max_length=32, default=generate_transfer_code)

    def send_owner_notification(self):
        """Send notification to owner. Returns boolean."""
        body = render_to_string('emails/new_shared_access.txt', {
            'car': self.car
        })
        subject = _('New shared access invitation has been created for your vehicle')
        try:
            send_mail(f'{subject} - OpenCARWINGS', body, settings.DEFAULT_FROM_EMAIL, [self.car.owner.email])
        except (smtplib.SMTPException, OSError):
            return False
        return True

    class Meta:
        indexes = [
            models.Index(fields=["user", "car"])
        ]
        constraints = [
            models.UniqueConstraint(fields=["user", "car"], name="unique_shared_access")
        ]