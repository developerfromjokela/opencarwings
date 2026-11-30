from dataclasses import dataclass, fields
from django.utils.translation import gettext_lazy as _
from django_stubs_ext import StrOrPromise

class TCUCoordinatorError(Exception):
    pass

class InvalidCommandError(TCUCoordinatorError):
    pass

class CommandArgumentError(TCUCoordinatorError):
    pass

class UnsupportedCommandError(TCUCoordinatorError):
    pass

class SMSError(TCUCoordinatorError):
    pass

class SMSProviderError(TCUCoordinatorError):
    error_msg = None

    def __init__(self, msg: str):
        self.error_msg = str(msg)

    def __str__(self):
        return self.error_msg

def _get_coordinator(code: str):
    parts = COORDINATORS.get(code).split('.')
    module = ".".join(parts[:-1])
    m = __import__( module )
    for comp in parts[1:]:
        m = getattr(m, comp)

    return m()

def get_supported_commands(code: str) -> list[int]:
    return list(_get_coordinator(code).SUPPORTED_COMMANDS)

def get_required_sms_types(code: str):
    return list(_get_coordinator(code).REQUIRED_SMS_TYPES)

def get_permissions(code: str):
    return list(_get_coordinator(code).PERMISSIONS)

def convert_abrp_for_coordinator(code: str):
    parts = COORDINATORS.get(code).split('.')
    module = ".".join(parts[:-1])
    m = __import__( module )
    for comp in parts[1:-1]:
        m = getattr(m, comp)
    try:
        return m.convert_abrp
    except AttributeError:
        return None

@dataclass(frozen=True)
class _Command:
    NO_COMMAND: int = 0
    REFRESH_DATA: int = 1
    CHARGE_START: int = 2
    AC_ON: int = 3
    AC_OFF: int = 4
    READ_CONFIGURATION: int = 5
    CHARGE_START_80: int = 6
    DOOR_UNLOCK: int = 7
    DOOR_LOCK: int = 8
    HORN: int = 9
    LIGHTS: int = 10
    HORN_AND_LIGHTS: int = 11
    STOP_HORN_LIGHTS: int = 12
    REMOTE_START: int = 13
    REMOTE_STOP: int = 14
    CONFIGURATION_REQUEST: int = 15
    END_BATTERY_LEASE: int = 16

    def __iter__(self):
        return (getattr(self, f.name) for f in fields(self))

    def __contains__(self, value):
        return value in tuple(self)

Command = _Command()

@dataclass(frozen=True)
class _CommonPermissions:
    READ_PROBE = "read_probe"
    BASIC_COMMANDS = "basic_commands"
    SENSITIVE_COMMANDS = "sensitive_commands"

    NAMES = {
        READ_PROBE: _("View Vehicle Journal"),
        BASIC_COMMANDS: _("Basic Vehicle Commands"),
        SENSITIVE_COMMANDS: _("Sensitive Vehicle Commands")
    }

    def __iter__(self):
        return (getattr(self, f.name) for f in fields(self))

    def __contains__(self, value):
        return value in tuple(self)

CommonPermissions = _CommonPermissions()

COORDINATORS = {
    'continental2012': "tculink.coordinators.continental2012.Continental2012",
    'ficosa2016': "tculink.coordinators.ficosa2016.Ficosa2016",
    'ficosarenault': "tculink.coordinators.ficosa2016.Ficosa2016", # TODO
}