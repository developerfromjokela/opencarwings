import logging
import os.path

from django.conf import settings
from django.utils.translation import gettext as _, activate, deactivate

from tculink.carwings_proto.autodj import NOT_FOUND_AUTODJ_ITEM, NOT_AUTHORIZED_AUTODJ_ITEM, CUSTOM_ICONS, ICONS
from tculink.carwings_proto.autodj.channels import get_info_channel_data
from tculink.carwings_proto.dataobjects import construct_chnmst_payload, construct_fvtchn_payload, build_autodj_payload, \
    compose_icndat
from tculink.carwings_proto.ext_favicon import get_user_icon
from tculink.carwings_proto.utils import get_cws_authenticated_car, carwings_lang_to_code

logger = logging.getLogger("carwings_apl")

def handle_icons_response(xml_data, returning_xml, icons):
    icon_files = []
    car = get_cws_authenticated_car(xml_data)
    custom_channels = {} if car is None else car.custom_channels

    for custom_icon in icons:
        if 0xFFEE <= custom_icon <= 0xFFFD: # custom icons range
            chan_pos = str(custom_icon-0xffee)
            if chan_pos in custom_channels:
                user_favicon = get_user_icon(custom_channels[chan_pos]['url'], skip_failed_cache=True)
                if user_favicon['valid']:
                    icon_files.append((f"ICN{custom_icon:04X}", compose_icndat(custom_icon, user_favicon['data'], user_favicon['data'])))
        elif custom_icon in CUSTOM_ICONS:
            filename, __  = CUSTOM_ICONS[custom_icon]
            icon_path = os.path.join(settings.BASE_DIR, 'ui', 'static', 'chanicons', filename)
            if os.path.isfile(icon_path) and os.path.getsize(icon_path) < 1801:
                try:
                    with open(icon_path, 'rb') as f:
                        img_data = f.read()
                except Exception as e:
                    img_data = None
                    logger.error("Could not read custom icon: %s", icon_path)
                    logger.exception(e)
                icon_files.append((f"ICN{custom_icon:04X}", compose_icndat(custom_icon, img_data, img_data)))
        elif custom_icon in ICONS:
            filename, __  = ICONS[custom_icon]
            icon_path = os.path.join(settings.BASE_DIR, 'ui', 'static', 'chanicons', filename)
            if os.path.isfile(icon_path) and os.path.getsize(icon_path) < 1801:
                try:
                    with open(icon_path, 'rb') as f:
                        img_data = f.read()
                except Exception as e:
                    img_data = None
                    logger.error("Could not read custom icon: %s", icon_path)
                    logger.exception(e)
                icon_files.append((f"ICN{custom_icon:04X}", compose_icndat(custom_icon, img_data, img_data)))
    return icon_files

def handle_directory_response(xml_data, returning_xml):

    activate(carwings_lang_to_code(xml_data['base_info'].get('navigation_settings', {}).get('language', '')))

    car = get_cws_authenticated_car(xml_data)
    channels, folders = get_info_channel_data(car)

    resp_file = construct_chnmst_payload(folders, channels)

    fav_channels = [
        {
            'id': 0xA000,
            'position': 1,
            'channel_id': 0x0000,
            'name1': str(_('Info from OpenCARWINGS')),
            'name2': str(_('Info from OpenCARWINGS')),
            'flag': 0x04
        }
    ]

    if car is not None:
        for pos, chan_id in car.favorite_channels.items():
            channel_info = next((x for x in channels if x['id'] == chan_id), None)
            if channel_info is not None:
                fav_channels.append({
                    'id': 40960+int(pos),
                    'position': int(pos),
                    'channel_id': chan_id,
                    'name1': channel_info['name1'],
                    'name2': channel_info['name2'],
                    'flag': 0x04
                })

    favt_file = construct_fvtchn_payload(fav_channels)

    deactivate()

    return [
        ("CHANINF", resp_file),
        ("FAVTINF", favt_file)
    ]

def handle_channel_response(xml_data, channel_id, returning_xml, flag):
    # Channel 0x270f/0x2328 is intended for channel directory refreshes (?), just provide directory and avoid the popup-
    # This channel is accessed 1-2 times per week.
    if channel_id == 0x270f or channel_id == 0x2328:
        return []
        return handle_directory_response(xml_data, returning_xml)

    car = get_cws_authenticated_car(xml_data)
    channels, folders = get_info_channel_data(car, True)

    channel = next((item for item in channels if item["id"] == channel_id), None)
    if channel is None or 'processor' not in channel:
        logger.warning(f"Channel not found: {channel_id}")
        resp_file = build_autodj_payload(
            0,
            channel_id,
            NOT_FOUND_AUTODJ_ITEM,
            {
                "type": 6,
                "data": b'\x01'
            },
            extra_fields={
                'stringField1': _('Data Channel not available'),
                'stringField2': _('Data Channel not available'),
                "mode0_processedFieldCntPos": 1,
                "mode0_countOfSomeItems3": 1,
                "countOfSomeItems": 1
            }
        )
        return [('NOTFOUND', resp_file)]

    if car is None and channel.get('auth', False) and not channel.get('internal', False):
        resp_file = build_autodj_payload(
            0,
            channel_id,
            NOT_AUTHORIZED_AUTODJ_ITEM,
            {
                "type": 6,
                "data": b'\x01'
            },
            extra_fields={
                'stringField1': _('Not authorized'),
                'stringField2': _('Not authorized'),
                "mode0_processedFieldCntPos": 1,
                "mode0_countOfSomeItems3": 1,
                "countOfSomeItems": 1
            }
        )
        return [('NOTAUTH', resp_file)]

    return channel['processor'](xml_data, returning_xml, channel_id, car, flag)