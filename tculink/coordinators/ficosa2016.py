from random import randint

from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from frozenlist import FrozenList
from rest_framework.exceptions import ValidationError

from db.models import Car
from tculink.coordinators import InvalidCommandError, SMSError, CommandArgumentError, Command, CommonPermissions
from tculink.coordinators.stub import TCULink, TCUPermission
from tculink.gdc_proto.acp245 import composer
from tculink.gdc_proto.ficosa import smshmac
from tculink.gdc_proto.ficosa.utils import command_to_destination_id, get_config_map_translated
from tculink.sms import send_using_provider, SMSType
from ui.serializers import FicosaConfigSerializer
from ui.utils import convert_tpms_pressure_kpa


def convert_abrp(car: Car):
    power = 0
    if car.ev_info.power_available:
        if car.ev_info.charging and car.ev_info.limit_chg_time != 2047:
            power = -1.2
        if car.ev_info.charging and car.ev_info.full_chg_time != 2047:
            power = -3.6
        if car.ev_info.charging and car.ev_info.obc_6kw != 4095 and car.ev_info.obc_6kw != 2047:
            power = -6.6
        if car.ev_info.quick_charging:
            power = -35  # this is just the most realistic chademo speed :)

    return {
        "power": power,
        "speed": 0,
        "soc": car.ev_info.soc_display if car.ev_info.soc_display > 0 else car.ev_info.soc,
        "is_charging": car.ev_info.charging,
        "is_dcfc": car.ev_info.quick_charging,
        "is_parked": car.ev_info.car_gear == 0,
        "capacity": ((car.ev_info.max_gids * (car.ev_info.soh / 100)) * 80) / 1000,
        "soe": str(car.ev_info.gids * 80),
        "soh": car.ev_info.soh,
        "odometer": car.odometer,
        "est_battery_range": car.ev_info.range_acon,
        "cabin_temp": car.ev_info.cabin_temp if car.ev_info.cabin_temp not in [-40, 87.5] and car.tcu_ver == "TCU033" else None,
        "tire_pressure_fl": round(convert_tpms_pressure_kpa(car.veh_health.tpms_fl)) if car.veh_health.tpms_fl is not None else 0,
        "tire_pressure_fr": round(convert_tpms_pressure_kpa(car.veh_health.tpms_fr)) if car.veh_health.tpms_fr is not None else 0,
        "tire_pressure_rl": round(convert_tpms_pressure_kpa(car.veh_health.tpms_rl)) if car.veh_health.tpms_rl is not None else 0,
        "tire_pressure_rr": round(convert_tpms_pressure_kpa(car.veh_health.tpms_rr)) if car.veh_health.tpms_rr is not None else 0,
    }

def validate_config_cmd(payload):
    payload_serializer = FicosaConfigSerializer(data=payload)
    payload_serializer.is_valid(raise_exception=True)
    config_map = get_config_map_translated()

    config_type = payload_serializer.validated_data["config_type"]
    if config_type not in config_map:
        raise CommandArgumentError("Config type invalid")

    fields = config_map[config_type]["fields"]
    destination_id = config_map[config_type]["destination"]

    if payload_serializer.validated_data["type"] == "send":
        field_data = payload_serializer.validated_data["data"]
        new_config = {}

        for field_key, field_info in fields.items():
            field_type = field_info["type"]
            if field_key not in field_data and field_type != 4 and not field_info.get("optional", False):
                raise CommandArgumentError(f"Missing configuration field {field_key}")

            if field_key in field_data:
                if field_type == 4:
                    if field_data[field_key] < 1:
                        raise CommandArgumentError(f"Service provisioning field {field_key} cannot be 0")
                    new_config[field_key] = field_data[field_key]
                else:
                    value = field_data[field_key]

                    if field_type == 0:
                        if field_info.get("max") and value > field_info["max"]:
                            raise CommandArgumentError(f"{field_info['label']} is more than {field_info['max']}")
                        if field_info.get("min") and value < field_info["min"]:
                            raise CommandArgumentError(f"{field_info['label']} is less than {field_info['min']}")
                        new_config[field_key] = int(value)

                    elif field_type == 1:
                        new_config[field_key] = value == True

                    elif field_type in (2, 3):
                        if field_info.get("max") and len(value) > field_info["max"]:
                            raise CommandArgumentError(f"{field_info['label']} is more than {field_info['max']} characters")
                        if field_info.get("min") and len(value) < field_info["min"]:
                            raise CommandArgumentError(f"{field_info['label']} is less than {field_info['min']} characters")

                        if field_type == 2:
                            if not value.isascii():
                                raise CommandArgumentError(f"{field_info['label']} must contain only ASCII characters")
                    elif field_type == 5:
                        avail_options = [x[0] for x in field_info.get("options", [])]
                        if value not in avail_options:
                            raise CommandArgumentError(f"{value} is not a valid option")

                    new_config[field_key] = value

        if not new_config:
            raise CommandArgumentError("No configuration fields to send!")
        return {"type": "send", "data": new_config, "config_type": config_type}, destination_id

    if payload_serializer.validated_data["type"] == "current":
        config_type = payload_serializer.validated_data["config_type"]
        if config_type not in config_map:
            raise CommandArgumentError("Config type invalid")
        if not config_map[config_type]["query_support"]:
            raise CommandArgumentError("Config type does not support querying current configuration")
        return {"type": "current", "config_type": config_type}, destination_id

    raise CommandArgumentError(f"Invalid type!")


class Ficosa2016(TCULink):
    CODE = 'ficosa2016'
    SUPPORTED_COMMANDS = FrozenList([
        Command.REFRESH_DATA,Command.CHARGE_START,Command.AC_ON,Command.AC_OFF,Command.DOOR_UNLOCK,
        Command.DOOR_LOCK,Command.HORN,Command.LIGHTS,Command.HORN_AND_LIGHTS,Command.STOP_HORN_LIGHTS,
        Command.REMOTE_START,Command.REMOTE_STOP,Command.CONFIGURATION_REQUEST,Command.END_BATTERY_LEASE
    ]) # 80% removed, not working
    REQUIRED_SMS_TYPES = FrozenList([SMSType.BINARY])
    PERMISSIONS = FrozenList([
        TCUPermission(code = CommonPermissions.BASIC_COMMANDS, name=CommonPermissions.NAMES[CommonPermissions.BASIC_COMMANDS], commands=FrozenList([Command.REFRESH_DATA, Command.CHARGE_START, Command.AC_ON, Command.AC_OFF])),
        TCUPermission(code = CommonPermissions.READ_PROBE, name=CommonPermissions.NAMES[CommonPermissions.READ_PROBE]),
        TCUPermission(code = CommonPermissions.SENSITIVE_COMMANDS, name=CommonPermissions.NAMES[CommonPermissions.SENSITIVE_COMMANDS], commands=FrozenList([
            Command.DOOR_UNLOCK,
            Command.DOOR_LOCK,
            Command.HORN,
            Command.LIGHTS, Command.HORN_AND_LIGHTS,
            Command.STOP_HORN_LIGHTS,
            Command.REMOTE_START,
            Command.REMOTE_STOP,
            Command.END_BATTERY_LEASE
        ]))
    ])

    def send_command(self, command: int, payload, car: Car):
        if command in Command and command in self.SUPPORTED_COMMANDS:
            # check if this is timer command
            timer_id = -1
            if payload is not None and set(payload) == {"timer"}:
                timer_id = payload["timer"]
                payload = None

            # check if command needs payload
            if payload is not None and command not in [Command.AC_ON, Command.CONFIGURATION_REQUEST]:
                raise CommandArgumentError("Command does not support payload field")
            if command == Command.CONFIGURATION_REQUEST:
                try:
                    payload, destination_id = validate_config_cmd(payload)
                except ValidationError as e:
                    raise CommandArgumentError(str(e))
            else:
                destination_id = command_to_destination_id(command)
            source_id = randint(128, 255)

            acp_msg = bytearray()

            acp_msg += composer.VersionFicosa(sw_version=2, hw_1=1, hw_2=0, hw_3=2).encode()
            acp_msg += composer.VehDesc(vin=car.vin, dcm=car.tcu_model).encode()
            acp_msg += destination_id.to_bytes(1, "little")
            acp_msg += source_id.to_bytes(1, "little")
            acp_msg +=  composer.Timestamp().encode()

            msg = bytearray()
            msg += composer.AppHeader(app_id=2, mcf=3, length=len(acp_msg), special_flag=1).encode()
            msg += acp_msg

            hmac_key = smshmac.HMAC_KEY
            if car.hmac_key and car.hmac_key is not None and len(car.hmac_key) > 0:
                hmac_key = bytes.fromhex(hmac_key)

            msg_hmac = smshmac.sms_acp_rn_hmac(msg, hmac_key)

            try:
                sms_result = send_using_provider(msg_hmac, car.sms_config, car.tcu_model)
                if not sms_result:
                    raise SMSError(_('Failed to send SMS message to TCU. Please try again in a moment.'))
            except Exception as e:
                raise SMSError(str(e))
            car.command_type = command
            # GDC range is from 0x7f - 0xff
            car.command_id = source_id
            car.command_requested = True
            car.command_result = -1

            if payload is None and timer_id != -1:
                payload = {"timer": timer_id}

            car.command_payload = payload
            car.command_request_time = timezone.now()
            car.save(update_fields=["command_type", "command_id", "command_requested",
                                    "command_result", "command_payload", "command_request_time"])
            return car
        else:
            raise InvalidCommandError()