"""BCF 2.1: un tema por colisión, con markup y viewpoint XML."""
import io, uuid, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

def xml(e): return ET.tostring(e, encoding="utf-8", xml_declaration=True)

def build(clashes, author):
    buf, now = io.BytesIO(), datetime.now(timezone.utc).isoformat()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bcf.version", '<?xml version="1.0" encoding="utf-8"?><Version VersionId="2.1"><DetailedVersion>2.1</DetailedVersion></Version>')
        for c in clashes:
            tid = str(uuid.uuid5(uuid.NAMESPACE_OID, c["a"] + c["b"]))  # estable entre exportaciones
            vid = str(uuid.uuid5(uuid.NAMESPACE_OID, tid))
            m = ET.Element("Markup")
            t = ET.SubElement(m, "Topic", Guid=tid, TopicType="Clash", TopicStatus="Open")
            for k, v in (("Title", c["title"]), ("CreationDate", now), ("CreationAuthor", author)):
                ET.SubElement(t, k).text = v
            vp = ET.SubElement(m, "Viewpoints", Guid=vid)
            ET.SubElement(vp, "Viewpoint").text = "viewpoint.bcfv"
            z.writestr(f"{tid}/markup.bcf", xml(m))
            info = ET.Element("VisualizationInfo", Guid=vid)
            comp = ET.SubElement(info, "Components")
            sel = ET.SubElement(comp, "Selection")
            for g in (c["a"], c["b"]): ET.SubElement(sel, "Component", IfcGuid=g)
            ET.SubElement(comp, "Visibility", DefaultVisibility="true")
            z.writestr(f"{tid}/viewpoint.bcfv", xml(info))
    return buf.getvalue()
