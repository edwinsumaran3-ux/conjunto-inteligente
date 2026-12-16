from backend.app.modules.digital_twin.domain.ifc_ingestion import parse_ifc_step, validate_ifc

S='''ISO-10303-21;HEADER;FILE_SCHEMA(('IFC4X3_ADD2'));ENDSEC;DATA;#1=IFCPROJECT('0PROJ',$,'Project',$,$,$,$,(#2),$);#2=IFCSITE('0SITE',$,'Site',$,$,$,$,$,.ELEMENT.,$,$,$,$,$);#3=IFCBUILDING('0BLDG',$,'Building',$,$,$,$,$,.ELEMENT.,$,$);#4=IFCSPACE('0SP',$,'Room 101',$,$,$,$,$,.ELEMENT.,$);#5=IFCRELAGGREGATES('0REL',$,$,$,#1,(#2));#6=IFCRELAGGREGATES('0REL2',$,$,$,#2,(#3));#7=IFCMATERIAL('muro',$,$);#8=IFCPROPERTYSINGLEVALUE('Color',$,IFCLABEL('Azul'),$);ENDSEC;END-ISO-10303-21;'''

def test_parse_ifc_schema_and_entities():
    p=parse_ifc_step(S)
    assert p['schema']=='IFC4X3_ADD2'
    assert p['entity_count']==8
    assert p['entity_types']['IFCBUILDING']==1


def test_non_root_entity_names_are_not_treated_as_global_ids():
    parsed = parse_ifc_step(S)
    material = next(item for item in parsed["entities_dict"] if item["entity_type"] == "IFCMATERIAL")
    prop = next(item for item in parsed["entities_dict"] if item["entity_type"] == "IFCPROPERTYSINGLEVALUE")

    assert material["global_id"] is None
    assert material["name"] == "muro"
    assert prop["global_id"] is None
    assert prop["name"] == "Color"


def test_ifc_validation_required_types():
    r=validate_ifc(S,required_types=['IFCPROJECT','IFCBUILDING'])
    assert r['valid'] is True
    assert r['duplicate_global_ids'] == []
    assert r['missing_global_ids'] == 0
    assert r['checks']['global_id_presence'] == 'pass'

def test_ifc_validation_reports_missing_type():
    r=validate_ifc(S,required_types=['IFCFACILITY'])
    assert r['valid'] is False
    assert r['missing_required_types']==['IFCFACILITY']

def test_nested_step_arguments_are_preserved():
    p=parse_ifc_step(S)
    project=p['by_id'][1]
    assert '#2' in project.args[7]


def test_ifc_validation_reports_honest_review_status():
    r=validate_ifc(S,required_types=['IFCPROJECT','IFCBUILDING'])
    assert r['professional_certification']=='blocked'
    assert r['review_status']=='requires_professional_review'
    assert r['checks']['professional_review']=='blocked'


