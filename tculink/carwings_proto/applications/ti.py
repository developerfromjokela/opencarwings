import logging
import xml.etree.ElementTree as ET

from django.conf import settings

from tculink.carwings_proto.databuffer import construct_carwings_filepacket, compress_carwings
from tculink.carwings_proto.xml import carwings_create_xmlfile_content

logger = logging.getLogger("probe")

DEBUG_ENABLED = hasattr(settings, "PROBE1_DEBUG") and settings.PROBE1_DEBUG

def handle_ti(xml_data, files):
    if 'send_data' in xml_data['service_info']['application']:
        outgoing_files = []

        filenames = []

        carwings_xml_root = ET.Element("carwings", version=xml_data.get('version', '2.2'))
        ET.SubElement(carwings_xml_root, "aut_inf", {"sts": "ok"})

        #srv_inf = ET.SubElement(carwings_xml_root, "srv_inf")
        #app_elm = ET.SubElement(srv_inf, "app", {"name": "TI"})

       # for filename in filenames:
       #     ET.SubElement(app_elm, "send_data", {"id_type": "file", "id": filename})


        op_inf = ET.SubElement(carwings_xml_root, "op_inf")
        ET.SubElement(op_inf, "timing", {"req": "normal"})

        xml_str = carwings_create_xmlfile_content(carwings_xml_root, cws_encoding=xml_data.get('encoding', 'utf-8'))
        outgoing_files.insert(0, ("response.xml", xml_str,))

        return compress_carwings(construct_carwings_filepacket(outgoing_files))
    return None