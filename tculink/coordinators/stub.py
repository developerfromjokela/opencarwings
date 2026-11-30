from dataclasses import dataclass
from typing import ClassVar
from django_stubs_ext import StrOrPromise
from frozenlist import FrozenList
from tculink.coordinators import COORDINATORS
from tculink.sms import SMSType
from db.models import Car
from django.utils.translation import gettext_lazy as _

def send_command_using_provider(command: int, payload: dict | None, car: Car):
    parts = COORDINATORS.get(car.tcu_type).split('.')
    module = ".".join(parts[:-1])
    m = __import__( module )
    for comp in parts[1:]:
        m = getattr(m, comp)

    coordinator = m()
    return coordinator.send_command(command, payload, car)

@dataclass(frozen=True)
class TCUPermission:
    code: str
    name: StrOrPromise|None = None
    commands: FrozenList[int] = FrozenList()

    def __post_init__(self):
        if self.name is None:
            object.__setattr__(self, "name", _(self.code))

# TCU command coordinator for different models
class TCULink:
    CODE: ClassVar[str]
    SUPPORTED_COMMANDS: ClassVar[list[int]]
    REQUIRED_SMS_TYPES: ClassVar[list[SMSType]]
    PERMISSIONS: ClassVar[list[TCUPermission]]

    def __init__(self):
        pass

    def send_command(self, command: int, payload: dict | None, car: Car):
        raise NotImplementedError()