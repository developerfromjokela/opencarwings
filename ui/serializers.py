from datetime import datetime, timezone
from urllib.parse import urljoin

import pytz
from django.conf import settings
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from drf_yasg.utils import swagger_serializer_method
from rest_framework import serializers
from rest_framework.exceptions import APIException

from db.models import Car, TCUConfiguration, LocationInfo, EVInfo, AlertHistory, SendToCarLocation, RoutePlan, \
    CRMDistanceRecord, CommandTimerSetting, VehicleHealthInfo, SENSITIVE_COMMANDS, SharedAccess, User, COMMAND_TYPES
from tculink.carwings_proto.autodj import ICONS
from tculink.carwings_proto.autodj.channels import get_info_channel_data
from tculink.coordinators import get_supported_commands, CommonPermissions, get_permissions
from ui.utils import convert_tpms_pressure_kpa
from tculink.utils import permissions
from django.utils import timezone as dj_timezone

class TCUConfigurationSerializer(serializers.ModelSerializer):
    last_updated = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    class Meta:
        model = TCUConfiguration
        fields = '__all__'


class LocationInfoSerializer(serializers.ModelSerializer):
    last_updated = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    class Meta:
        model = LocationInfo
        fields = '__all__'

class SendToCarLocationSerializer(serializers.ModelSerializer):
    lat = serializers.DecimalField(max_digits=20, decimal_places=10)
    lon = serializers.DecimalField(max_digits=20, decimal_places=10)
    name = serializers.CharField(max_length=32)
    created_at = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    class Meta:
        model = SendToCarLocation
        fields = '__all__'

class RoutePlanSerializer(serializers.ModelSerializer):
    name = serializers.CharField(max_length=31)
    created_at = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    start_name = serializers.CharField(max_length=30)
    start_lat = serializers.DecimalField(max_digits=20, decimal_places=10)
    start_lon = serializers.DecimalField(max_digits=20, decimal_places=10)
    finish_name = serializers.CharField(max_length=30)
    finish_lat = serializers.DecimalField(max_digits=20, decimal_places=10)
    finish_lon = serializers.DecimalField(max_digits=20, decimal_places=10)
    point1_name = serializers.CharField(max_length=30, allow_blank=True, allow_null=True, required=False)
    point1_lat = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point1_lon = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point2_name = serializers.CharField(max_length=30, allow_blank=True, allow_null=True, required=False)
    point2_lat = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point2_lon = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point3_name = serializers.CharField(max_length=30, allow_blank=True, allow_null=True, required=False)
    point3_lat = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point3_lon = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point4_name = serializers.CharField(max_length=30, allow_blank=True, allow_null=True, required=False)
    point4_lat = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point4_lon = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point5_name = serializers.CharField(max_length=30, allow_blank=True, allow_null=True, required=False)
    point5_lat = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    point5_lon = serializers.DecimalField(max_digits=20, decimal_places=10, allow_null=True, required=False)
    class Meta:
        model = RoutePlan
        fields = '__all__'

# for update
class SendToCarLocationGenericSerializer(serializers.Serializer):
    lat = serializers.DecimalField(max_digits=20, decimal_places=10)
    lon = serializers.DecimalField(max_digits=20, decimal_places=10)
    name = serializers.CharField(max_length=32)

class EVInfoSerializer(serializers.ModelSerializer):
    last_updated = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    class Meta:
        model = EVInfo
        fields = '__all__'

class VehicleHealthInfoSerializer(serializers.ModelSerializer):
    last_updated = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    tpms_fr_float = serializers.FloatField(read_only=True)
    tpms_fl_float = serializers.FloatField(read_only=True)
    tpms_rr_float = serializers.FloatField(read_only=True)
    tpms_rl_float = serializers.FloatField(read_only=True)
    class Meta:
        model = VehicleHealthInfo
        fields = '__all__'


    def to_representation(self, instance):
        val = super().to_representation(instance)
        val["tpms_fr"] = round(convert_tpms_pressure_kpa(instance.tpms_fr))
        val["tpms_fr_float"] = convert_tpms_pressure_kpa(instance.tpms_fr)
        val["tpms_fl"] = round(convert_tpms_pressure_kpa(instance.tpms_fl))
        val["tpms_fl_float"] = convert_tpms_pressure_kpa(instance.tpms_fl)
        val["tpms_rr"] = round(convert_tpms_pressure_kpa(instance.tpms_rr))
        val["tpms_rr_float"] = convert_tpms_pressure_kpa(instance.tpms_rr)
        val["tpms_rl"] = round(convert_tpms_pressure_kpa(instance.tpms_rl))
        val["tpms_rl_float"] = convert_tpms_pressure_kpa(instance.tpms_rl)
        return val

class EVInfoUpdatingSerializer(serializers.ModelSerializer):
    class Meta:
        model = EVInfo
        fields = ['force_soc_display']

class AlertHistorySerializer(serializers.ModelSerializer):
    type_display = serializers.CharField(source='get_type_display')
    timestamp = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    class Meta:
        model = AlertHistory
        fields = ['id', 'type', 'type_display', 'timestamp', 'command_id', 'additional_data']

class CommandTimerSettingSerializer(serializers.ModelSerializer):
    command_type_display = serializers.CharField(source='get_command_type_display', allow_blank=True, required=False)
    last_command_result_display = serializers.CharField(source='get_last_command_result_display', allow_blank=True, required=False)
    timer_type_display = serializers.CharField(source='get_timer_type_display', allow_blank=True, required=False)
    last_command_execution = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)

    class Meta:
        model = CommandTimerSetting
        read_only_fields = ('command_type_display', 'last_command_result_display', 'timer_type_display'),
        fields = '__all__'
        extra_kwargs = {
            'command_type_display': {'read_only': True},
            'last_command_result_display': {'read_only': True},
            'timer_type_display': {'read_only': True},
        }

    def validate(self, attrs):
        enabled = attrs.get('enabled', getattr(self.instance, 'enabled', False))
        timer_type = attrs.get('timer_type', getattr(self.instance, 'timer_type', None))
        date_val = attrs.get('date', getattr(self.instance, 'date', None))
        time_val = attrs.get('time', getattr(self.instance, 'time', None))
        command_type = attrs.get('command_type', getattr(self.instance, 'command_type', None))

        if command_type in SENSITIVE_COMMANDS:
            raise serializers.ValidationError({'error': 'Sensitive commands cannot be used with timers'})

        if enabled and timer_type == 0:
            if not date_val or not time_val:
                raise serializers.ValidationError({
                    'error': 'Both date and time are required for timer_type 0.'
                })

            combined_datetime = datetime.combine(date_val, time_val).replace(tzinfo=timezone.utc)
            now_utc = datetime.now(timezone.utc)

            if combined_datetime <= now_utc:
                raise serializers.ValidationError({
                    'error': 'Date and time must be in the future.'
                })

        return attrs

class SharedAccessSerializer(serializers.ModelSerializer):
    class Meta:
        model = SharedAccess
        fields = ('id', 'access_start', 'access_end', 'admin_access', 'permissions')

    def validate(self, attrs):
        raise Exception('Serializer does not support validation!')

class SimpleUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'email')

class SharedAccessOwnerSerializer(serializers.ModelSerializer):
    user = SimpleUserSerializer(read_only=True, required=False)
    transfer_url = serializers.SerializerMethodField()
    permissions = serializers.ListField(child=serializers.CharField(max_length=50), required=False, max_length=50)

    class Meta:
        model = SharedAccess
        fields = ('id', 'access_start', 'access_end', 'admin_access', 'permissions', 'transfer_code', 'user', 'transfer_url')
        read_only_fields = ('id', 'transfer_code', 'user', 'transfer_url')

    def transfer_absolute_url(self, obj):
        return reverse('shared_access_claim', args=[obj.transfer_code])

    def get_transfer_url(self, obj):
        if obj.user is not None:
            return None
        return urljoin(settings.SITE_URL, self.transfer_absolute_url(obj))

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context['request']
        car_vin = request.parser_context['kwargs']['vin']
        try:
            car = Car.objects.get(vin=car_vin, owner=request.user)
            attrs['car_id'] = car.pk
        except Car.DoesNotExist:
            raise APIException(_("Vehicle not found or insufficient permissions"), 404)

        permissions = attrs.get("permissions", getattr(self.instance, "permissions", []))
        start = attrs.get("access_start", getattr(self.instance, "access_start", None))
        end = attrs.get("access_end", getattr(self.instance, "access_end", None))
        admin = attrs.get("admin_access", getattr(self.instance, "admin_access", False))

        if start is None:
            start = dj_timezone.now()

        if admin:
            permissions = []
            attrs['permissions'] = []
        supported = {p.code for p in get_permissions(car.tcu_type)}
        invalid = set(permissions) - supported
        if invalid:
            raise serializers.ValidationError(
                {"error": f"Unsupported permission(s): {sorted(invalid)}"}
            )

        if end and end <= start:
            raise serializers.ValidationError(
                {"error": "access_end must be after access_start."}
            )

        return attrs

class SharedAccessModifySerializer(SharedAccessOwnerSerializer):
    otp_code = serializers.RegexField(
        required=False, allow_blank=True, max_length=6, regex=r'^[0-9]{6}$', write_only=True,
    )

    def validate(self, attrs):
        otp_code = attrs.pop('otp_code', None)
        attrs = super().validate(attrs)
        user = self.context['request'].user
        if user.is_2fa_enabled() and not user.verify_otp(otp_code):
            raise serializers.ValidationError({'error': _("Invalid OTP, please try again")})
        return attrs

    class Meta(SharedAccessOwnerSerializer.Meta):
        fields = SharedAccessOwnerSerializer.Meta.fields + ('otp_code',)

class CarSerializerMinimal(serializers.ModelSerializer):
    tcu_configuration = TCUConfigurationSerializer()
    location = LocationInfoSerializer()
    ev_info = EVInfoSerializer()
    send_to_car_location_all = SendToCarLocationSerializer(many=True, source='send_to_car_location')
    route_plans = RoutePlanSerializer(many=True)
    timer_commands = serializers.ListSerializer(default=list, read_only=True, child=CommandTimerSettingSerializer(many=True), source='get_timer_commands')
    sms_config = serializers.JSONField(read_only=True, default=dict, source='get_sms_config')
    last_connection = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    command_type_display = serializers.CharField(source='get_command_type_display')
    command_result_display = serializers.CharField(source='get_command_result_display')
    command_request_time = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)

    def get_timer_commands(self, _):
        return []

    def get_sms_config(self, _):
        return {}

    class Meta:
        model = Car
        fields = ('id', 'vin', 'last_connection', 'nickname', 'tcu_configuration', 'location', 'ev_info',
                  'send_to_car_location_all', 'route_plans', 'timer_commands', 'owner', 'carrier', 'signal_level',
                  'tcu_type', 'sms_config', 'command_requested', 'command_request_time', 'command_result',
                  'command_result_display', 'command_type', 'command_type_display', 'command_id', 'command_payload')

def _choices_help(choices):
    return ', '.join(f'{value} = {label}' for value, label in choices)

class CarSerializer(serializers.ModelSerializer):
    tcu_configuration = TCUConfigurationSerializer()
    location = LocationInfoSerializer()
    ev_info = EVInfoSerializer()
    veh_health = VehicleHealthInfoSerializer(required=False, read_only=True, allow_null=True)
    send_to_car_location_all = SendToCarLocationSerializer(many=True, source='send_to_car_location')
    send_to_car_location = serializers.SerializerMethodField()
    route_plans = RoutePlanSerializer(many=True)
    command_type_display = serializers.CharField(source='get_command_type_display')
    command_result_display = serializers.CharField(source='get_command_result_display')
    timer_commands = CommandTimerSettingSerializer(many=True)
    command_request_time = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    last_connection = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    supported_commands = serializers.ListField(child=serializers.ChoiceField(choices=COMMAND_TYPES), required=False, read_only=True, help_text=_choices_help(COMMAND_TYPES))
    sensitive_commands = serializers.ListField(child=serializers.ChoiceField(choices=COMMAND_TYPES), required=False, read_only=True, help_text=_choices_help(COMMAND_TYPES))
    command_pin_enforced = serializers.BooleanField(required=False, read_only=True)
    shared_access = SharedAccessSerializer(read_only=True, required=False)
    abrp_token = serializers.CharField(read_only=True, required=False)
    hmac_key = serializers.CharField(read_only=True, required=False)
    owner_username = serializers.CharField(read_only=True, required=False)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if hasattr(instance, 'shared_access'):
            data['owner_username'] = instance.owner.username
            if not instance.shared_access.admin_access:
                for admin_field in ["abrp_token", "hmac_key"]:
                    del data[admin_field]
            if not instance.shared_access.admin_access and CommonPermissions.BASIC_COMMANDS not in instance.shared_access.permissions:
                del data["favorite_channels"]
                del data["custom_channels"]
            data['supported_commands'] = permissions.allowed_commands_shared_access(instance.shared_access)
            if len(data['supported_commands']) == 0: # if no commands allowed, hide command related fields
                data["sms_config"] = {}
                data["timer_commands"] = []
        else:
            data['supported_commands'] = get_supported_commands(instance.tcu_type)
        data['sensitive_commands'] = SENSITIVE_COMMANDS
        data['command_pin_enforced'] = hasattr(settings, 'PIN_ENFORCE') and settings.PIN_ENFORCE
        return data

    @swagger_serializer_method(serializer_or_field=SendToCarLocationSerializer(read_only=True, allow_null=True, many=False))
    def get_send_to_car_location(self, obj):
        location = obj.send_to_car_location.order_by('-created_at').first()
        return SendToCarLocationSerializer(location, many=False, read_only=True).data if location else None

    class Meta:
        model = Car
        fields = '__all__'


class CarUpdatingSerializer(serializers.ModelSerializer):
    send_to_car_location = SendToCarLocationSerializer(required=False, allow_null=True)
    send_to_car_location_all = SendToCarLocationSerializer(required=False, allow_null=True, many=True)
    route_plans = RoutePlanSerializer(many=True, required=False)
    ev_info = EVInfoUpdatingSerializer(required=False)
    favorite_channels = serializers.JSONField(required=False)
    custom_channels = serializers.JSONField(required=False)
    class Meta:
        model = Car
        fields = [ 'send_to_car_location', 'send_to_car_location_all', 'ev_info', 'route_plans', 'favorite_channels', 'custom_channels']

    def update(self, instance, validated_data):
        if 'send_to_car_location' in validated_data:
            if validated_data.get('send_to_car_location', None) is not None:
                send_to_car_location = SendToCarLocation()
                send_to_car_location.name = validated_data.get('send_to_car_location').get('name')
                send_to_car_location.lat = validated_data.get('send_to_car_location').get('lat')
                send_to_car_location.lon = validated_data.get('send_to_car_location').get('lon')
                send_to_car_location.save()

                instance.send_to_car_location.add(send_to_car_location)

                if instance.send_to_car_location.count() > 6:
                    oldest_item = instance.send_to_car_location.order_by('created_at').first()
                    if oldest_item:
                        instance.send_to_car_location.remove(oldest_item)
                        oldest_item.delete()
        elif 'send_to_car_location_all' in validated_data:
            if validated_data.get('send_to_car_location_all', None) is not None:
                instance.send_to_car_location.all().delete()
                for item in validated_data['send_to_car_location_all'][:6]:
                    send_to_car_location = SendToCarLocation()
                    for key, value in item.items():
                        if hasattr(send_to_car_location, key):
                            setattr(send_to_car_location, key, value)
                    send_to_car_location.save()

                    instance.send_to_car_location.add(send_to_car_location)

        if 'route_plans' in validated_data:
            if validated_data.get('route_plans', None) is not None:
                instance.route_plans.all().delete()
                for item in validated_data['route_plans'][:5]:
                    route_plan = RoutePlan()
                    route_plan.name = item.get('name')
                    for key, value in item.items():
                        if hasattr(route_plan, key):
                            setattr(route_plan, key, value)
                    route_plan.save()
                    instance.route_plans.add(route_plan)

        if 'custom_channels' in validated_data and isinstance(validated_data['custom_channels'], dict):
            chandict = validated_data['custom_channels']
            validated_customchandict = {}
            for i in range(16):
                i = str(i)
                if i in chandict:
                    chanitem = chandict[i]
                    if 'name' in chanitem and 'icon' in chanitem and 'url' in chanitem:
                        validated_customchandict[i] = {
                            'name': chanitem['name'][:30],
                            'icon': next((x[0] for x in list(ICONS.values()) if x[0] == chanitem['icon']), "info.png"),
                            'url': chanitem['url'][:255],
                            'location': chanitem.get('location', False) or False,
                        }
            instance.custom_channels = validated_customchandict
        if 'favorite_channels' in validated_data and isinstance(validated_data['favorite_channels'], dict):
            chandict = validated_data['favorite_channels']
            all_chans, _ = get_info_channel_data(instance)
            validated_chandict = {}
            for i in range(2, 16+1):
                i = str(i)
                if i in chandict:
                    chan_id = chandict[i]
                    if next((x for x in all_chans if x['id'] == chan_id), None) is not None:
                        validated_chandict[i] = chan_id
            instance.favorite_channels = validated_chandict

        if validated_data.get('ev_info', None) is not None:
            if instance.ev_info is None:
                instance.ev_info = EVInfo()
            instance.ev_info.force_soc_display = validated_data.get('ev_info').get('force_soc_display')
            instance.ev_info.save()
        instance.save()
        return instance

class CarSerializerList(serializers.ModelSerializer):
    ev_info = EVInfoSerializer()
    location = LocationInfoSerializer()
    last_connection = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    shared_access = SharedAccessSerializer(read_only=True, required=False)
    class Meta:
        model = Car
        fields = ('vin', 'last_connection', 'nickname', 'ev_info', 'location', 'carrier', 'signal_level', 'tcu_type', 'shared_access')

class CommandResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    car = CarSerializer()

class CommandErrorSerializer(serializers.Serializer):
    error = serializers.CharField()

class StatusSerializer(serializers.Serializer):
    status = serializers.BooleanField(required=True)
    cause = serializers.CharField(required=False)

class AlertHistoryFullSerializer(serializers.ModelSerializer):
    type_display = serializers.CharField(source='get_type_display')
    car = CarSerializerMinimal(required=False)
    timestamp = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)

    class Meta:
        model = AlertHistory
        fields = ['id', 'type', 'type_display', 'timestamp', 'command_id', 'additional_data', 'car']

class MapLinkResolverInputSerializer(serializers.Serializer):
    url = serializers.CharField(max_length=1024)

class MapLinkResolvedLocation(serializers.Serializer):
    lat = serializers.DecimalField(max_digits=20, decimal_places=10)
    lon = serializers.DecimalField(max_digits=20, decimal_places=10)
    name = serializers.CharField()
    address = serializers.CharField()

class MapLinkResolverResponseSerializer(StatusSerializer):
    location = MapLinkResolvedLocation(allow_null=True, required=False)

class CRMDistanceRecordSerializer(serializers.ModelSerializer):
    timestamp = serializers.DateTimeField(read_only=True, default_timezone=pytz.utc)
    class Meta:
        model = CRMDistanceRecord
        fields = ['timestamp', 'consumed_wh', 'regenerated_wh', 'latitude', 'longitude', 'road_type']

    def to_representation(self, instance):
        super_obj = super().to_representation(instance)
        super_obj["consumed_wh"] = super_obj["consumed_wh"] / 1000
        super_obj["regenerated_wh"] = super_obj["regenerated_wh"] / 100000
        return super_obj

class FicosaConfigSerializer(serializers.Serializer):
    type = serializers.CharField(max_length=8, required=True)
    config_type = serializers.CharField(max_length=16, required=True)
    data = serializers.JSONField(required=False, default={})

class TCUPermissionSerializer(serializers.Serializer):
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    commands = serializers.ListSerializer(child=serializers.IntegerField(), default=list)
