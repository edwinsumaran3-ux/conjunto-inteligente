from __future__ import annotations

import base64
import json
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from backend.app.modules.reporting.application.construction_report_agent import (
    render_construction_report_xlsx,
)


CONFIRM = "[POR CONFIRMAR]"
PHASES = [
    "Preliminares y replanteo",
    "Cimentación",
    "Estructura",
    "Mampostería y cubierta",
    "Instalaciones MEP",
    "Acabados y carpintería",
    "Pruebas y entrega",
]


def _first_value(source: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = source.get(key)
        if value not in (None, ""):
            return value
    return None


def build_construction_presentation(report: dict[str, Any]) -> dict[str, Any]:
    models = report["models"]
    model = models[0] if len(models) == 1 else {}
    metadata = model.get("metadata") if isinstance(model.get("metadata"), dict) else {}
    project = _first_value(metadata, ("project_name", "name", "site_name")) or (
        model.get("model_key") if model else CONFIRM
    )
    client = _first_value(metadata, ("client_name", "client", "owner_name")) or CONFIRM
    location = _first_value(metadata, ("location", "city", "municipality", "address")) or CONFIRM
    bim_url = _first_value(metadata, ("public_bim_url", "bim_viewer_url"))
    if not isinstance(bim_url, str) or urlparse(bim_url).scheme not in {"http", "https"}:
        bim_url = None
    area = _first_value(metadata, ("built_area_m2", "constructed_area_m2", "area_m2")) or CONFIRM
    lot_area = _first_value(metadata, ("lot_area_m2", "site_area_m2")) or CONFIRM
    floors = _first_value(metadata, ("floor_count", "floors", "levels"))
    if floors is None:
        floors = sum(
            int(row["entity_count"])
            for row in report["entity_types"]
            if row["entity_type"] == "IFCBUILDINGSTOREY"
        ) or CONFIRM
    units = _first_value(metadata, ("unit_count", "units", "dwelling_count")) or CONFIRM
    quote_dates = [
        row["observed_on"]
        for row in report["materials"]
        if row.get("observed_on")
    ]
    currency_set = {
        row["currency"]
        for row in report["materials"]
        if row.get("currency")
    }
    currency = next(iter(currency_set)) if len(currency_set) == 1 else (
        "Multimoneda" if currency_set else CONFIRM
    )
    price_date = max(quote_dates) if quote_dates else CONFIRM
    material_budget = report.get("material_budget", {})
    material_subtotals = material_budget.get("priced_subtotal_by_currency", {})
    budget_items = [
        f"Subtotal cotizado vigente de materiales · {code} {amount}"
        for code, amount in material_subtotals.items()
    ]
    entity_counts = Counter()
    for row in report["entity_types"]:
        entity_counts[row["entity_type"]] += int(row["entity_count"])
    material_categories = Counter(
        row["category"] for row in report["materials"] if row.get("category")
    )
    system_type_prefixes = {
        "Estructura y cerramientos": (
            "IFCBEAM", "IFCCOLUMN", "IFCFOOTING", "IFCMEMBER", "IFCPILE",
            "IFCPLATE", "IFCROOF", "IFCRAMP", "IFCSLAB", "IFCSTAIR", "IFCWALL",
        ),
        "Eléctrico": (
            "IFCCABLE", "IFCELECTRIC", "IFCJUNCTIONBOX", "IFCLIGHTFIXTURE",
            "IFCLIGHTINGFIXTURE", "IFCOUTLET", "IFCPROTECTIVEDEVICE",
            "IFCSWITCHINGDEVICE", "IFCTRANSFORMER",
        ),
        "Hidráulico y gas": (
            "IFCGAS", "IFCPIPE", "IFCPLUMBINGFIXTURE", "IFCPUMP",
            "IFCSANITARYTERMINAL", "IFCTANK", "IFCVALVE", "IFCWASTETERMINAL",
        ),
        "Ventilación y HVAC": (
            "IFCAIRHANDLINGUNIT", "IFCAIRTERMINAL", "IFCBOILER", "IFCCOIL",
            "IFCCOMPRESSOR", "IFCCOOLINGTOWER", "IFCCHILLER", "IFCDAMPER",
            "IFCDUCT", "IFCFAN", "IFCFILTER", "IFCHEATEXCHANGER",
            "IFCHUMIDIFIER", "IFCUNITARYEQUIPMENT",
        ),
    }
    systems = []
    for label, prefixes in system_type_prefixes.items():
        count = sum(
            value for entity_type, value in entity_counts.items()
            if entity_type.upper().startswith(prefixes)
        )
        systems.append({
            "title": label,
            "body": (
                f"{count} elementos de tipos IFC reconocidos"
                if count else "[POR CONFIRMAR] No identificados por tipo IFC en este corte."
            ),
        })

    def slide(slide_id: str, kind: str, eyebrow: str, title: str, **values: Any) -> dict[str, Any]:
        narration = values.get("narracion") or title
        return {
            "id": slide_id,
            "tipo": kind,
            "k": eyebrow,
            "h": title,
            "dark": len(slides) % 2 == 0,
            "narracion": narration,
            "notas": values.pop("notas", ""),
            "img": values.pop("img", None),
            **values,
        }

    slides: list[dict[str, Any]] = []
    slides.append(slide(
        "portada", "portada", "Propuesta profesional · Conjunto Inteligente", str(project),
        subtitle="Propuesta de construcción para",
        facts=[f"Cliente · {client}", "Versión · v1.0", f"Emisión · {report['generated_at'][:10]}"],
        disclaimer="Documento confidencial · Sujeto a validación de diseños, estudios y licencias.",
        notas="Datos de cliente, marca y contacto pendientes de confirmación.",
    ))
    slides.append(slide(
        "resumen", "kpis", "Resumen ejecutivo", "Tu proyecto en cuatro cifras",
        kpis=[
            {"etiqueta": "Inversión", "valor": CONFIRM, "nota": currency},
            {"etiqueta": "Plazo", "valor": CONFIRM, "nota": "Duración por definir"},
            {"etiqueta": "Área construida", "valor": area, "nota": "m²"},
            {"etiqueta": "Entrega", "valor": CONFIRM, "nota": "Fecha contractual por definir"},
        ],
        notas="La plataforma aún no tiene presupuesto ni cronograma vinculados al modelo.",
    ))
    slides.append(slide(
        "alcance-cliente", "texto", "01 · Entendimiento", "Entendimos tu proyecto",
        lead=f"Proyecto {project} · {location}",
        items=["Necesidades del cliente", "Objetivos y restricciones", "Criterios de aceptación"],
        callout=CONFIRM,
        notas="Completar con el brief del cliente, necesidades, condiciones del lote y restricciones aprobadas.",
    ))
    slides.append(slide(
        "que-se-construye", "lista_check", "02 · Alcance", "Qué se va a construir",
        items=[
            f"Modelo BIM: {model.get('model_key', CONFIRM)} · versión {model.get('version', CONFIRM)}",
            f"Área de lote: {lot_area} m²",
            f"Área construida: {area} m² · niveles: {floors} · unidades: {units}",
            (
                "Registros IFC totales (incluyen elementos, geometría, relaciones y propiedades): "
                f"{report['summary']['ifc_entity_count']}"
            ),
        ],
        notas="Las áreas y unidades solo se presentan si aparecen explícitamente en metadatos del modelo.",
    ))
    slides.append(slide(
        "recorrido-bim", "texto", "03 · Experiencia espacial", "Recorrido virtual del gemelo digital",
        lead="Explora el modelo BIM y revisa los espacios, niveles y elementos registrados.",
        items=[
            f"URL pública del visor: {bim_url or CONFIRM}",
            "Recorrido panorámico: confirmar que las vistas 360° estén publicadas.",
        ],
        link=bim_url,
        notas="El visor BIM está integrado en la plataforma. El informe no inventa panoramas si el modelo no los contiene.",
    ))
    slides.append(slide(
        "interiores", "carrusel_h", "04 · Diseño interior", "Ambientes y acabados",
        cards=[
            {"title": "Paleta y estilo", "body": CONFIRM},
            {"title": "Mobiliario por ambiente", "body": CONFIRM},
            {"title": "Iluminación y detalles", "body": CONFIRM},
        ],
        notas="La plataforma debe registrar selección y aprobación de mobiliario, paleta y especificaciones para completar esta sección.",
    ))
    slides.append(slide(
        "sistemas", "carrusel_h", "05 · Coordinación técnica", "Sistemas del proyecto",
        cards=systems,
        notas=(
            "Conteos por clases IFC físicas reconocidas; no sustituyen el diseño ni memorias técnicas. "
            "Los proxies y tipos no clasificados requieren revisión."
        ),
    ))
    slides.append(slide(
        "materiales", "grafico_barras", "06 · Especificación", "Materiales y precios de referencia",
        chart=[{"label": key, "value": value} for key, value in material_categories.most_common(8)],
        summary=(
            f"{report['summary']['material_assignment_count']} selecciones de material registradas "
            f"en la plataforma · precios observados al {price_date}"
        ),
        notas="Las observaciones de precio no son una confirmación de compra; consultar fuente, fecha y unidad en el Excel.",
    ))
    slides.append(slide(
        "metodo", "linea_tiempo", "07 · Método constructivo", "Cómo se desarrollará la obra",
        items=[
            {"title": phase, "body": "Secuencia de referencia · por validar con diseños y contratista"}
            for phase in PHASES
        ],
        notas="Secuencia orientativa; no es una programación aprobada ni una promesa contractual de plazo.",
    ))
    slides.append(slide(
        "inversion", "texto", "08 · Inversión", "Inversión total",
        lead=f"{CONFIRM} {currency}",
        items=[
            f"Metrados preliminares de losas IFC · {len(report.get('bim_quantities', []))} elementos",
            *budget_items,
            "Costos directos restantes, AIU e impuestos · por completar y validar",
        ],
        callout="El subtotal de materiales no es el costo total de obra ni un presupuesto aprobado.",
        dark=True,
        notas="Los metrados y cotizaciones se detallan en la hoja Metrados y costo BIM del Excel adjunto.",
    ))
    slides.append(slide(
        "capitulos", "tabla", "09 · Presupuesto", "Desglose por capítulos",
        columns=["Capítulo", "Presupuesto", "Costo real", "Variación"],
        rows=[[phase, CONFIRM, CONFIRM, CONFIRM] for phase in PHASES],
        notas="Las partidas permanecen como pendientes hasta vincular APU, metrados y documentos de costo.",
    ))
    slides.append(slide(
        "recursos", "carrusel_h", "10 · Recursos", "Mano de obra, equipos y suministros",
        cards=[
            {"title": "Mano de obra", "body": CONFIRM},
            {"title": "Maquinaria y equipos", "body": CONFIRM},
            {"title": "Suministros y subcontratos", "body": CONFIRM},
        ],
        notas="No hay precios ni cantidades verificables asociados a estos capítulos del proyecto.",
    ))
    slides.append(slide(
        "escenarios", "comparativo", "11 · Alternativas", "Escenarios de alcance",
        scenarios=[
            {"name": "Económico", "budget": CONFIRM, "duration": CONFIRM, "scope": "Acabados y exclusiones por definir"},
            {"name": "Base", "budget": CONFIRM, "duration": CONFIRM, "scope": "Especificación aprobada pendiente"},
            {"name": "Premium", "budget": CONFIRM, "duration": CONFIRM, "scope": "Mejoras y diferencias pendientes"},
        ],
        notas="El selector cambia la alternativa visible, pero no calcula valores sin un presupuesto por escenario.",
    ))
    slides.append(slide(
        "cronograma", "gantt", "12 · Plazo", "Cronograma e hitos",
        items=[{"title": phase, "start": CONFIRM, "duration": CONFIRM, "status": "No programada"} for phase in PHASES],
        notas="No existe cronograma registrado. El Gantt muestra los campos pendientes, no fechas inferidas.",
    ))
    slides.append(slide(
        "flujo-caja", "grafico_linea", "13 · Desembolsos", "Flujo de caja y plan de pagos",
        points=[],
        callout=f"{CONFIRM} · El plan de pagos requiere presupuesto, hitos y condiciones contractuales.",
        notas="Sin presupuesto aprobado no se trazan curva S ni pagos proyectados.",
    ))
    slides.append(slide(
        "detalle-etapas", "carrusel_v", "14 · Entregables", "Cada etapa, sus entregables",
        cards=[
            {"title": phase, "body": f"Plazo: {CONFIRM} · Costo: {CONFIRM} · Entregable: por definir"}
            for phase in PHASES
        ],
        notas="Plantilla de etapas sugerida para revisión; reemplazar por etapas contratadas.",
    ))
    slides.append(slide(
        "riesgos", "riesgos", "15 · Control", "Riesgos y mitigación",
        items=[
            {"title": "Clima y sitio", "body": "Probabilidad e impacto [POR EVALUAR]"},
            {"title": "Precios y abastecimiento", "body": "Vigencia de cotizaciones y proveedores [POR VERIFICAR]"},
            {"title": "Diseños, permisos y coordinación", "body": "Responsables y fechas [POR CONFIRMAR]"},
        ],
        notas="La matriz requiere revisión por el equipo de proyecto antes de enviarse al cliente.",
    ))
    slides.append(slide(
        "cumplimiento", "lista_check", "16 · Requisitos", "Permisos y cumplimiento normativo",
        items=[
            "Licencia y permisos aplicables · [POR VERIFICAR]",
            "NSR-10 · aplicabilidad y revisión vigente [POR VERIFICAR]",
            "RETIE / RAS / gas · aplicabilidad por especialidad [POR VERIFICAR]",
            f"Ubicación para determinar jurisdicción: {location}",
        ],
        notas="No se da por hecho que una norma aplique sin confirmar ubicación, alcance y versión vigente.",
    ))
    slides.append(slide(
        "garantias", "lista_check", "17 · Entrega", "Garantías y postventa",
        items=["Garantías por sistema y proveedor · [POR CONFIRMAR]", "Manuales y fichas de activos · [POR CONFIRMAR]", "Plan de mantenimiento y capacitación · [POR CONFIRMAR]"],
        notas="Acordar garantías, responsables, exclusiones y tiempos de respuesta antes de emitir oferta.",
    ))
    slides.append(slide(
        "equipo", "texto", "18 · Equipo", "Una propuesta respaldada por BIM",
        lead="Modelo BIM integrado a la plataforma y datos trazables.",
        items=["Experiencia de la empresa · [POR CONFIRMAR]", "Equipo responsable y matrículas · [POR CONFIRMAR]", "Referencias verificables · [POR CONFIRMAR]"],
        notas="No se atribuye al contratista experiencia o certificaciones no registradas.",
    ))
    slides.append(slide(
        "supuestos", "carrusel_h", "19 · Transparencia", "Supuestos, fuentes y exclusiones",
        cards=[
            {"title": "Fecha de precios", "body": str(price_date)},
            {"title": "Vigencia de oferta", "body": CONFIRM},
            {"title": "Alcance incluido/excluido", "body": CONFIRM},
            {"title": "Ajuste por variación de precios", "body": CONFIRM},
        ],
        disclaimer="Mock/estimación sujeta a validación de diseños definitivos, estudios de suelos y licencias. No constituye contrato.",
        notas="La fecha corresponde a la última observación importada; la fuente, tipo, moneda y vigencia deben revisarse.",
    ))
    slides.append(slide(
        "version-propuesta", "texto", "20 · Control documental", "Versión y trazabilidad",
        lead="Propuesta v1.0",
        items=[f"Datos consultados: {report['generated_at']}", f"Modelo: {model.get('model_key', CONFIRM)}", "Historial de revisiones: [POR CONFIRMAR]"],
        notas="Cada descarga es una nueva instantánea. El historial de propuestas aún no se persiste.",
    ))
    slides.append(slide(
        "proximos-pasos", "linea_tiempo", "21 · Aprobación", "Próximos pasos",
        items=[
            {"title": "Completar datos y alcance", "body": "Cliente y equipo · fecha por confirmar"},
            {"title": "Validar costos y cronograma", "body": "APU, cotizaciones y responsables"},
            {"title": "Aprobar propuesta y contrato", "body": "Vigencia y firma por confirmar"},
        ],
        notas="La aceptación digital no está conectada al ERP; usar el proceso contractual vigente.",
    ))
    slides.append(slide(
        "pendientes", "lista_check", "22 · Preparación", "Datos pendientes antes de enviar",
        items=[
            "Cliente, ubicación, tipología y contacto",
            "Áreas aprobadas, pisos, programa y alcance",
            "Presupuesto/APU, costos por etapa, impuestos y escenarios",
            "Cronograma, fechas, hitos y flujo de caja",
            "Permisos, garantías, exclusiones, marca y vigencia",
        ],
        notas="La lista se genera desde los campos no disponibles en el corte actual.",
    ))
    slides.append(slide(
        "aceptacion", "cta", "23 · Cierre", "Construyamos la siguiente etapa",
        client=client,
        project=str(project),
        investment=CONFIRM,
        duration=CONFIRM,
        whatsapp=CONFIRM,
        contact=["Teléfono · [POR CONFIRMAR]", "Correo · [POR CONFIRMAR]", f"Ubicación · {location}"],
        disclaimer="Documento confidencial. Oferta sujeta a validación y aprobación contractual.",
        dark=True,
        notas="El botón de compartir permite elegir destinatario cuando no hay un WhatsApp empresarial configurado.",
    ))

    return {
        "meta": {
            "proyecto": str(project),
            "cliente": str(client),
            "version": "v1.0",
            "fecha": report["generated_at"][:10],
            "moneda": currency,
            "fecha_precios": price_date,
            "modelo": model.get("id", report.get("selected_model_id") or CONFIRM),
            "recorrido_url": bim_url or CONFIRM,
        },
        "slides": slides,
        "anexos": {
            "xlsx_filename": "presupuesto-y-datos-del-proyecto.xlsx",
            "xlsx_base64": base64.b64encode(render_construction_report_xlsx(report)).decode("ascii"),
        },
    }


def _script_json(value: dict[str, Any]) -> str:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


PRESENTATION_SCRIPT = r"""
const data=JSON.parse(document.getElementById('proposal-data').textContent);
const deck=document.getElementById('deck'),live=document.getElementById('live');
const progress=document.getElementById('progress'),counter=document.getElementById('counter');
const selector=document.getElementById('slide-select'),status=document.getElementById('status');
const slides=data.slides;let current=0,mode='horizontal',presenter=false,scenario='Base';
const node=(tag,cls,text)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined&&text!==null)el.textContent=String(text);return el};
function add(parent,tag,cls,text){const el=node(tag,cls,text);parent.append(el);return el}
function makeList(parent,items){const list=add(parent,'ul','slide-list');for(const item of items||[]){const text=typeof item==='string'?item:(item.body||item.title||'');add(list,'li','',text)}}
function makeTable(parent,slide){const wrap=add(parent,'div','slide-table');const filter=add(wrap,'input','table-filter');filter.type='search';filter.placeholder='Filtrar capítulos';filter.setAttribute('aria-label','Filtrar capítulos');const table=add(wrap,'table','');const head=add(table,'thead','');const tr=add(head,'tr','');for(const name of slide.columns||[]){const th=add(tr,'th','',name);th.tabIndex=0;th.setAttribute('role','button');th.setAttribute('aria-label','Ordenar por '+name)}const body=add(table,'tbody','');const rows=(slide.rows||[]).map(row=>[...row]);let sortColumn=-1,ascending=true;
function draw(query=''){body.replaceChildren();let visible=rows.filter(row=>row.join(' ').toLowerCase().includes(query.toLowerCase()));if(sortColumn>=0)visible.sort((a,b)=>String(a[sortColumn]).localeCompare(String(b[sortColumn]),'es',{numeric:true})*(ascending?1:-1));for(const row of visible){const r=add(body,'tr','');for(const value of row)add(r,'td','',value)}if(!visible.length){const r=add(body,'tr','');add(r,'td','','Sin partidas registradas; presupuesto por confirmar.').colSpan=(slide.columns||[]).length||1}}
filter.addEventListener('input',()=>draw(filter.value));Array.from(tr.children).forEach((th,index)=>{const sort=()=>{ascending=sortColumn===index?!ascending:true;sortColumn=index;draw(filter.value)};th.addEventListener('click',sort);th.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();sort()}})});draw()}
function makeChart(parent,items){const rows=items||[];if(!rows.length){add(parent,'p','placeholder','[POR CONFIRMAR] No hay datos suficientes para este gráfico.');return}const max=Math.max(...rows.map(row=>Number(row.value)||0),1);const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox',`0 0 800 ${Math.max(100,rows.length*54+18)}`);svg.setAttribute('role','img');svg.setAttribute('aria-label','Gráfico estadístico del proyecto');rows.forEach((row,index)=>{const y=12+index*54,text=document.createElementNS(svg.namespaceURI,'text');text.setAttribute('x','4');text.setAttribute('y',String(y+18));text.setAttribute('class','chart-text');text.textContent=String(row.label);svg.append(text);const rect=document.createElementNS(svg.namespaceURI,'rect');rect.setAttribute('x','250');rect.setAttribute('y',String(y));rect.setAttribute('width',String(Math.max(4,470*(Number(row.value)||0)/max)));rect.setAttribute('height','28');rect.setAttribute('rx','7');rect.setAttribute('class','chart-rect');svg.append(rect);const val=document.createElementNS(svg.namespaceURI,'text');val.setAttribute('x',String(260+470*(Number(row.value)||0)/max));val.setAttribute('y',String(y+19));val.setAttribute('class','chart-text chart-value');val.textContent=String(row.value);svg.append(val)});parent.append(svg)}
function makeCarousel(parent,slide){const vertical=slide.tipo==='carrusel_v';const outer=add(parent,'div',vertical?'nested nested-v':'nested nested-h');const track=add(outer,'div','nested-track');const cards=slide.cards||[];cards.forEach(card=>{const box=add(track,'article','nested-card');add(box,'h3','',card.title||'');add(box,'p','',card.body||'')});const dots=add(outer,'div','nested-dots');cards.forEach((card,index)=>{const b=add(dots,'button','dot',String(index+1));b.type='button';b.setAttribute('aria-label','Ver '+(card.title||'elemento'));b.addEventListener('click',()=>track.children[index].scrollIntoView({behavior:reduced?'auto':'smooth',block:'nearest',inline:'nearest'}))})}
function render(slide,index){const section=add(deck,'section',`slide${slide.dark?' slide-dark':''}`);section.id='slide-'+slide.id;section.setAttribute('aria-labelledby','title-'+slide.id);const content=add(section,'div','slide-content');add(content,'p','slide-eyebrow',slide.k);add(content,'h1','slide-title',slide.h).id='title-'+slide.id;
if(slide.tipo==='portada'){add(content,'p','cover-subtitle',slide.subtitle);add(content,'p','cover-project',data.meta.proyecto);for(const fact of slide.facts||[])add(content,'p','cover-fact',fact);add(content,'p','slide-disclaimer',slide.disclaimer||'')}
else if(slide.tipo==='kpis'){const grid=add(content,'div','kpi-grid');for(const k of slide.kpis||[]){const card=add(grid,'article','kpi');add(card,'span','',k.etiqueta);add(card,'strong','kpi-value',k.valor);add(card,'small','',k.nota||'')}} 
else if(slide.tipo==='tabla')makeTable(content,slide);
else if(slide.tipo==='grafico_barras')makeChart(content,slide.chart);
else if(slide.tipo==='carrusel_h'||slide.tipo==='carrusel_v')makeCarousel(content,slide);
else if(slide.tipo==='gantt'){const chart=add(content,'div','gantt');for(const item of slide.items||[]){const row=add(chart,'div','gantt-row');add(row,'span','',item.title);const bar=add(row,'div','gantt-bar');bar.setAttribute('aria-label',item.status+'; plazo '+item.duration);add(bar,'i','');add(row,'small','',item.start+' · '+item.duration)}} 
else if(slide.tipo==='comparativo'){const select=add(content,'select','scenario-select');select.setAttribute('aria-label','Seleccionar escenario de propuesta');const output=add(content,'div','scenario-card');const paint=()=>{const row=(slide.scenarios||[]).find(x=>x.name===select.value)||slide.scenarios?.[0];scenario=row?.name||'Base';output.replaceChildren();add(output,'h2','',row?.name||'');add(output,'p','','Inversión: '+(row?.budget||'[POR CONFIRMAR]'));add(output,'p','','Plazo: '+(row?.duration||'[POR CONFIRMAR]'));add(output,'p','',row?.scope||'')};for(const item of slide.scenarios||[]){const option=add(select,'option','',item.name);option.value=item.name}select.value=scenario;select.addEventListener('change',paint);paint()}
else if(slide.tipo==='grafico_linea'){add(content,'p','placeholder',slide.callout||'[POR CONFIRMAR] No hay flujo aprobado.');const svg=add(content,'div','line-placeholder');add(svg,'span','','Flujo de caja / curva S');add(svg,'strong','', '[POR CONFIRMAR]')}
else if(slide.tipo==='riesgos'){const grid=add(content,'div','risk-grid');for(const item of slide.items||[]){const card=add(grid,'article','risk-card');add(card,'strong','',item.title);add(card,'p','',item.body)}}
else if(slide.tipo==='cta'){add(content,'p','cover-project',slide.project);add(content,'p','',`Cliente · ${slide.client}`);add(content,'div','cta-grid');for(const item of slide.contact||[])add(content.lastChild,'span','',item);add(content,'p','investment',`Inversión · ${slide.investment}   Plazo · ${slide.duration}`);add(content,'p','slide-disclaimer',slide.disclaimer||'')}
else if(slide.tipo==='lista_check'||slide.tipo==='linea_tiempo'){makeList(content,slide.items)}
else{if(slide.lead)add(content,'p','slide-lead',slide.lead);if(slide.items)makeList(content,slide.items);if(slide.callout)add(content,'p','callout',slide.callout);if(slide.link){const a=add(content,'a','slide-link','Abrir visor BIM ↗');a.href=slide.link;a.target='_blank';a.rel='noopener noreferrer'}if(slide.summary)add(content,'p','slide-lead',slide.summary);if(slide.chart)makeChart(content,slide.chart)}
if(presenter&&slide.notas){const details=add(content,'details','speaker-notes');add(details,'summary','','Notas del presentador');add(details,'p','',slide.notas)}
}
const reduced=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
slides.forEach((slide,index)=>{const option=add(selector,'option','',`${index+1}. ${slide.h}`);option.value=String(index);render(slide,index)});
function go(index){current=Math.max(0,Math.min(slides.length-1,index));const target=document.getElementById('slide-'+slides[current].id);target?.scrollIntoView({behavior:reduced?'auto':'smooth',block:'start',inline:'start'});update()}
function update(){const denominator=Math.max(1,slides.length);counter.textContent=`${current+1} / ${denominator}`;selector.value=String(current);progress.style.width=`${((current+1)/denominator)*100}%`;live.textContent=`Lámina ${current+1} de ${denominator}: ${slides[current].h}`}
function setMode(){mode=mode==='horizontal'?'vertical':'horizontal';deck.classList.toggle('vertical',mode==='vertical');document.getElementById('mode').textContent=mode==='horizontal'?'Ver en vertical':'Ver en horizontal';document.getElementById('mode').setAttribute('aria-pressed',String(mode==='vertical'));go(current)}
function listen(){if(!('speechSynthesis'in window)){status.textContent='La voz del navegador no está disponible.';return}window.speechSynthesis.cancel();const utterance=new SpeechSynthesisUtterance(slides[current].narracion||slides[current].h);const voices=window.speechSynthesis.getVoices();const voice=voices.find(v=>v.lang.toLowerCase()==='es-co')||voices.find(v=>v.lang.toLowerCase().startsWith('es'));if(voice){utterance.voice=voice;utterance.lang=voice.lang}else utterance.lang='es-CO';window.speechSynthesis.speak(utterance);status.textContent='Narración del navegador; no se encontró audio pregrabado.'}
function downloadExcel(){const bytes=atob(data.anexos.xlsx_base64),array=new Uint8Array(bytes.length);for(let i=0;i<bytes.length;i++)array[i]=bytes.charCodeAt(i);const blob=new Blob([array],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=data.anexos.xlsx_filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),0)}
function share(){const text=`Propuesta de construcción: ${data.meta.proyecto} · Cliente: ${data.meta.cliente} · Inversión: [POR CONFIRMAR] · Plazo: [POR CONFIRMAR]`;const whatsapp=()=>window.open(`https://wa.me/?text=${encodeURIComponent(text)}`,'_blank','noopener,noreferrer');if(navigator.share){navigator.share({title:'Propuesta de construcción',text}).catch(error=>{if(error.name!=='AbortError')whatsapp()})}else whatsapp()}
document.getElementById('mode').addEventListener('click',setMode);document.getElementById('prev').addEventListener('click',()=>go(current-1));document.getElementById('next').addEventListener('click',()=>go(current+1));document.getElementById('slide-select').addEventListener('change',event=>go(Number(event.target.value)));document.getElementById('print').addEventListener('click',()=>window.print());document.getElementById('xlsx').addEventListener('click',downloadExcel);document.getElementById('share').addEventListener('click',share);document.getElementById('listen').addEventListener('click',listen);
document.getElementById('presenter').addEventListener('click',event=>{presenter=!presenter;document.body.classList.toggle('presenter-mode',presenter);event.currentTarget.setAttribute('aria-pressed',String(presenter));document.querySelectorAll('.speaker-notes').forEach(notes=>notes.open=presenter)});
selector.addEventListener('change',event=>go(Number(event.target.value)));
deck.addEventListener('scroll',()=>{const axis=mode==='horizontal'?'left':'top',size=mode==='horizontal'?deck.clientWidth:deck.clientHeight;const offset=mode==='horizontal'?deck.scrollLeft:deck.scrollTop;const next=Math.round(offset/Math.max(1,size));if(next!==current&&next>=0&&next<slides.length){current=next;update()}},{passive:true});
window.addEventListener('keydown',event=>{if(event.altKey||event.ctrlKey||event.metaKey||/INPUT|SELECT|TEXTAREA/.test(event.target.tagName))return;if(event.key==='ArrowRight'||event.key==='ArrowDown'){event.preventDefault();go(current+1)}else if(event.key==='ArrowLeft'||event.key==='ArrowUp'){event.preventDefault();go(current-1)}else if(event.key==='Home'){event.preventDefault();go(0)}else if(event.key==='End'){event.preventDefault();go(slides.length-1)}});
update();
"""


def render_interactive_proposal_html(report: dict[str, Any]) -> str:
    proposal = build_construction_presentation(report)
    payload = _script_json(proposal)
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark"><title>Propuesta de construcción</title>
<style>
:root{{--ink:#17251f;--muted:#69776f;--green:#176d4c;--accent:#d39b3d;--paper:#f4f6f1;--dark:#10221c;--line:#dce4dc;--card:#fff;--font:system-ui,-apple-system,"Segoe UI",sans-serif}}
*{{box-sizing:border-box}}html,body{{margin:0;width:100%;height:100%;font-family:var(--font);background:var(--dark);color:var(--ink)}}button,select,input{{font:inherit}}button:focus-visible,select:focus-visible,input:focus-visible,a:focus-visible,th:focus-visible{{outline:3px solid #e6b353;outline-offset:3px}}
.progress{{position:fixed;z-index:20;inset:0 auto auto 0;height:4px;width:0;background:#80d2a3;transition:width .2s}}.toolbar{{position:fixed;z-index:15;top:10px;left:50%;transform:translateX(-50%);display:flex;max-width:calc(100vw - 24px);align-items:center;gap:6px;padding:7px;border:1px solid #ffffff30;border-radius:14px;background:#10221ceF;box-shadow:0 10px 32px #0005;backdrop-filter:blur(14px)}}.toolbar button,.toolbar select{{min-height:42px;padding:0 11px;border:1px solid #456357;border-radius:9px;color:#eff8f1;background:#1a3228;font-size:12px;cursor:pointer}}.toolbar button:hover{{background:#234535}}.toolbar button:disabled{{opacity:.45;cursor:default}}.toolbar .primary{{border-color:#5c956f;background:#246344}}.counter{{min-width:55px;color:#d9e8dd;font-size:12px;text-align:center}}.toolbar select{{max-width:min(250px,28vw)}}.toolbar button span{{white-space:nowrap}}.toolbar [aria-pressed=true]{{border-color:#e2bb70;color:#f5d894}}.live{{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}}
.deck{{display:flex;width:100vw;height:100dvh;overflow-x:auto;overflow-y:hidden;scroll-snap-type:x mandatory;scrollbar-width:none;overscroll-behavior:contain}}.deck::-webkit-scrollbar,.nested-track::-webkit-scrollbar{{display:none}}.deck.vertical{{flex-direction:column;overflow-x:hidden;overflow-y:auto;scroll-snap-type:y mandatory}}
.slide{{position:relative;display:grid;flex:0 0 100vw;width:100vw;min-height:100dvh;overflow-y:auto;place-items:center;padding:95px clamp(22px,6vw,92px) 42px;scroll-snap-align:start;background:radial-gradient(ellipse at 86% 14%,#dcebdc 0,transparent 36%),var(--paper)}}.slide:nth-child(even){{background-color:#fff}}.deck.vertical .slide{{flex-basis:100dvh;width:100%;height:100dvh;min-height:100dvh}}.slide-dark{{color:#f3f6ee;background:radial-gradient(ellipse at 90% 15%,#226749 0,transparent 40%),linear-gradient(130deg,#0d211a,#153d2c 65%,#10251d)}}.slide-content{{width:min(1120px,100%);margin:auto}}.slide-eyebrow{{margin:0 0 14px;color:var(--green);font-size:12px;font-weight:800;letter-spacing:.16em;text-transform:uppercase}}.slide-dark .slide-eyebrow{{color:#b7e5c4}}.slide-title{{max-width:1000px;margin:0 0 24px;font-size:clamp(34px,6vw,76px);line-height:1.04;letter-spacing:-.055em}}.slide-lead{{max-width:780px;color:var(--muted);font-size:clamp(18px,2.4vw,27px);line-height:1.45}}.slide-dark .slide-lead,.slide-dark .slide-list,.slide-dark .cover-fact,.slide-dark .slide-disclaimer{{color:#d3e2d7}}.cover-subtitle{{margin:0;color:#a8c8b3;font-size:clamp(17px,2.5vw,25px)}}.cover-project{{margin:10px 0 25px;color:#fff;font-size:clamp(40px,8vw,100px);font-weight:750;line-height:1;letter-spacing:-.06em;overflow-wrap:anywhere}}.cover-fact{{margin:7px 0;color:#dfede1;font-size:15px}}.slide-disclaimer{{margin-top:28px;color:#c1d0c4;font-size:12px}}
.kpi-grid{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px}}.kpi{{min-height:155px;padding:21px;border:1px solid var(--line);border-radius:16px;background:var(--card);box-shadow:0 12px 32px #213b2610}}.kpi span,.kpi small{{display:block;color:var(--muted);font-size:13px}}.kpi strong{{display:block;margin:20px 0 7px;color:var(--green);font-size:clamp(23px,3vw,39px);overflow-wrap:anywhere}}.slide-dark .kpi{{border-color:#ffffff20;background:#ffffff12}}.slide-dark .kpi span,.slide-dark .kpi small{{color:#c3d6c9}}
.slide-list{{display:grid;gap:12px;max-width:900px;margin:0;padding:0;list-style:none}}.slide-list li{{position:relative;padding:14px 18px 14px 44px;border:1px solid var(--line);border-radius:12px;background:#ffffffb8;font-size:clamp(15px,1.8vw,20px);line-height:1.45}}.slide-list li::before{{position:absolute;left:17px;top:15px;color:var(--green);content:"✓";font-weight:900}}.slide-dark .slide-list li{{border-color:#ffffff2e;background:#ffffff12;color:#eff7ef}}
.slide-link{{display:inline-flex;min-height:48px;align-items:center;margin-top:16px;padding:0 17px;border-radius:10px;color:#fff;background:var(--green);font-weight:700;text-decoration:none}}.callout,.placeholder{{margin-top:18px;padding:14px 17px;border:1px solid #d6b76c;border-radius:11px;color:#654d20;background:#fff7df;font-size:14px}}.slide-dark .callout,.slide-dark .placeholder{{color:#f2dda6;background:#493a1e;border-color:#94743c}}
.chart-shell{{max-width:960px;padding:24px;border:1px solid var(--line);border-radius:17px;background:#fff}}.chart-shell svg{{width:100%;height:auto;overflow:visible}}.chart-text{{fill:#344a3c;font-size:13px}}.chart-value{{font-weight:800}}.chart-rect{{fill:#37865e}}.slide-dark .chart-shell{{border-color:#ffffff25;background:#ffffffed}}
.nested{{max-width:100%;margin-top:22px}}.nested-track{{display:flex;gap:12px;overflow:auto;scroll-snap-type:x mandatory;scrollbar-width:thin}}.nested-v .nested-track{{max-height:55vh;flex-direction:column;scroll-snap-type:y mandatory}}.nested-card{{display:flex;min-width:min(320px,80vw);min-height:190px;flex-direction:column;justify-content:center;padding:24px;border:1px solid var(--line);border-radius:16px;background:#fff;scroll-snap-align:center}}.nested-card h3{{margin:0 0 12px;color:var(--green);font-size:23px}}.nested-card p{{margin:0;color:var(--muted);font-size:16px;line-height:1.55}}.nested-dots{{display:flex;gap:7px;margin-top:12px}}.dot{{width:34px;height:34px;border:1px solid #829287;border-radius:50%;color:var(--ink);background:#fff;cursor:pointer}}.nested-v .nested-card{{min-height:145px}}
.slide-table{{max-width:1050px;overflow:auto;border:1px solid var(--line);border-radius:14px;background:#fff}}.table-filter{{width:100%;min-height:44px;padding:8px 12px;border:0;border-bottom:1px solid var(--line)}}.slide-table table{{width:100%;border-collapse:collapse}}.slide-table th,.slide-table td{{padding:13px 15px;border-bottom:1px solid #e5ebe5;text-align:left}}.slide-table th{{color:#fff;background:#1a6345;cursor:pointer}}.slide-table td{{font-size:14px}}.slide-table tr:last-child td{{border-bottom:0}}
.gantt{{display:grid;gap:12px;max-width:1000px}}.gantt-row{{display:grid;grid-template-columns:minmax(170px,1fr) minmax(100px,2fr) minmax(170px,1fr);align-items:center;gap:12px}}.gantt-row>span{{font-weight:700}}.gantt-row small{{color:var(--muted)}}.gantt-bar{{height:19px;border-radius:20px;background:#e6ebe4}}.gantt-bar i{{display:block;width:0;height:100%;border-radius:inherit;background:#41976a}}.scenario-select{{min-height:46px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:#fff}}.scenario-card{{max-width:700px;margin-top:15px;padding:22px;border:1px solid var(--line);border-radius:15px;background:#fff}}.scenario-card h2{{color:var(--green)}}.line-placeholder{{display:flex;min-height:150px;align-items:center;justify-content:space-between;margin-top:20px;padding:25px;border:1px dashed #9ca99e;border-radius:15px;color:var(--muted);background:linear-gradient(160deg,#fff,#edf3ed)}}.line-placeholder strong{{font-size:26px;color:var(--green)}}
.risk-grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px}}.risk-card{{padding:20px;border:1px solid #e5d7b4;border-radius:14px;background:#fff9e9}}.risk-card strong{{font-size:18px}}.risk-card p{{color:var(--muted);line-height:1.5}}.cta-grid{{display:grid;gap:8px;color:#d9e8dc}}.investment{{font-size:clamp(20px,3vw,36px);font-weight:750}}.speaker-notes{{margin-top:20px;padding:13px 15px;border:1px dashed #91a397;border-radius:10px;color:var(--muted);background:#fff9}}.speaker-notes summary{{cursor:pointer;font-weight:700}}.presenter-mode .speaker-notes{{display:block}}.toolbar-status{{position:fixed;z-index:18;bottom:12px;left:50%;transform:translateX(-50%);padding:8px 12px;border-radius:9px;color:#e8f4e8;background:#10221ceF;font-size:12px}}.print-only{{display:none}}
@media(max-width:850px){{.toolbar{{left:8px;right:8px;max-width:none;transform:none;justify-content:center;flex-wrap:wrap}}.toolbar button{{padding:0 9px}}.toolbar select{{max-width:34vw}}.slide{{padding:135px 22px 35px}}.kpi-grid{{grid-template-columns:repeat(2,minmax(0,1fr))}}.risk-grid{{grid-template-columns:1fr}}}}
@media(max-width:520px){{.toolbar{{top:6px;gap:4px;padding:5px}}.toolbar button,.toolbar select{{min-height:40px;font-size:11px}}.toolbar button .long-label{{display:none}}.toolbar select{{max-width:42vw}}.counter{{min-width:48px;font-size:11px}}.slide{{padding:160px 17px 30px}}.kpi-grid{{gap:8px}}.kpi{{min-height:130px;padding:14px}}.kpi strong{{margin:14px 0 5px}}.nested-card{{min-width:84vw;padding:18px}}.gantt-row{{grid-template-columns:1fr;gap:5px}}.gantt-row small{{margin-bottom:8px}}.slide-table th,.slide-table td{{padding:10px;font-size:12px}}}}
@media(prefers-reduced-motion:reduce){{*,*::before,*::after{{scroll-behavior:auto!important;animation-duration:.01ms!important;transition-duration:.01ms!important}}}}
@media print{{@page{{size:A4 landscape;margin:10mm}}html,body{{height:auto;background:white!important;color:#111!important}}.toolbar,.progress,.toolbar-status{{display:none!important}}.deck,.deck.vertical{{display:block;width:auto;height:auto;overflow:visible}}.slide,.deck.vertical .slide{{display:block;width:100%;height:180mm;min-height:180mm;overflow:hidden;padding:18mm 15mm;break-after:page;page-break-after:always;print-color-adjust:exact;-webkit-print-color-adjust:exact}}.slide:last-child{{break-after:auto;page-break-after:auto}}.speaker-notes,.speaker-notes[open]{{display:block}}.nested-track{{overflow:visible;flex-wrap:wrap}}.nested-card{{min-width:29%;min-height:35mm}}.nested-dots{{display:none}}.table-filter{{display:none}}.slide-table{{max-width:100%;overflow:visible}}.slide-table td,.slide-table th{{padding:6px;font-size:9pt}}.print-only{{display:block}}}}
</style></head><body>
<div class="progress" id="progress"></div>
<nav class="toolbar" aria-label="Controles de la presentación">
<button id="mode" type="button" aria-pressed="false">Ver en vertical</button>
<button id="prev" type="button" aria-label="Lámina anterior">◀</button><span class="counter" id="counter" aria-live="polite"></span>
<select id="slide-select" aria-label="Seleccionar lámina"></select><button id="next" type="button" aria-label="Lámina siguiente">▶</button>
<button id="listen" type="button" aria-label="Escuchar narración">🔊</button>
<button id="presenter" type="button" aria-pressed="false"><span class="long-label">Modo presentador</span><span class="short-label">Notas</span></button>
<button id="print" type="button"><span class="long-label">Guardar PDF</span><span class="short-label">PDF</span></button>
<button id="xlsx" type="button">Excel</button><button id="share" type="button">WhatsApp</button>
</nav>
<span class="live" id="live" aria-live="polite"></span><span class="toolbar-status" id="status" aria-live="polite">Propuesta confidencial · Datos pendientes marcados</span>
<main class="deck" id="deck" aria-label="Propuesta de construcción"></main>
<script id="proposal-data" type="application/json">{payload}</script>
<script>{PRESENTATION_SCRIPT}</script></body></html>"""
