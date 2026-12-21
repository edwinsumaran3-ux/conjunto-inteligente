import { ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import { ConstructionReport, DashboardApi } from './api';
import './styles/constructionReports.css';

const integerFormat = new Intl.NumberFormat('es-CO');
const dateTimeFormat = new Intl.DateTimeFormat('es-CO', { dateStyle: 'medium', timeStyle: 'short' });

function messageFrom(error: unknown): string {
  return error instanceof Error ? error.message : 'No fue posible generar el informe.';
}

function showDate(value: string | null | undefined): string {
  if (!value) return 'Sin registro';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? 'Fecha no disponible' : dateTimeFormat.format(parsed);
}

function showAmount(amount: string | null, currency: string | null): string {
  if (!amount) return 'Sin registro';
  if (!currency || !/^[A-Z]{3}$/.test(currency)) return `${amount} ${currency ?? ''}`.trim();
  const value = Number(amount);
  if (!Number.isFinite(value)) return `${amount} ${currency}`;
  try {
    return new Intl.NumberFormat('es-CO', { style: 'currency', currency, maximumFractionDigits: 2 }).format(value);
  } catch (reason) {
    if (!(reason instanceof RangeError)) throw reason;
    return `${amount} ${currency}`;
  }
}

function showQuantity(value: string | null | undefined, maximumFractionDigits = 3): string {
  if (value == null) return '—';
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? new Intl.NumberFormat('es-CO', { maximumFractionDigits }).format(parsed)
    : value;
}

function budgetStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    METRADO_O_UNIDAD_PENDIENTE: 'Metrado o unidad pendiente',
    COTIZACION_PENDIENTE: 'Cotización pendiente',
    FECHA_DE_COTIZACION_FUTURA: 'Fecha de cotización futura',
    COTIZACION_VENCIDA: 'Cotización vencida',
    REFERENCIA_NO_CONFIRMADA: 'Referencia sin vigencia confirmada',
    COTIZACION_VIGENTE_PENDIENTE_DE_APROBACION: 'Cotización vigente · requiere aprobación',
  };
  return labels[status] ?? status;
}

function EntityChart({ rows }: { rows: ConstructionReport['entity_types'] }) {
  const topRows = rows.slice(0, 7);
  const max = Math.max(...topRows.map((row) => row.entity_count), 1);
  if (!topRows.length) return <p className="report-empty">El modelo no tiene entidades IFC contabilizadas.</p>;
  return (
    <div className="report-chart" role="img" aria-label="Gráfico de cantidad de entidades IFC por tipo">
      {topRows.map((row) => (
        <div className="report-chart-row" key={`${row.model_version_id}-${row.entity_type}`}>
          <span title={row.entity_type}>{row.entity_type}</span>
          <div className="report-chart-track"><i style={{ width: `${Math.max(3, (row.entity_count / max) * 100)}%` }} /></div>
          <strong>{integerFormat.format(row.entity_count)}</strong>
        </div>
      ))}
    </div>
  );
}

function DataTable({ children }: { children: ReactNode }) {
  return <div className="report-table-wrap"><table className="module-table">{children}</table></div>;
}

export function ConstructionReportsModule({ api }: { api: DashboardApi }) {
  const [report, setReport] = useState<ConstructionReport | null>(null);
  const [availableModels, setAvailableModels] = useState<ConstructionReport['models']>([]);
  const [modelVersionId, setModelVersionId] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [downloadError, setDownloadError] = useState('');
  const [downloading, setDownloading] = useState<'html' | 'details' | 'xlsx' | null>(null);
  const requestId = useRef(0);
  const totalSlabVolume = report?.bim_quantities.reduce((total, row) => {
    const volume = Number(row.volume_m3);
    return Number.isFinite(volume) ? total + volume : total;
  }, 0) ?? 0;

  const refresh = useCallback(async (selectedModelId = modelVersionId) => {
    const activeRequest = ++requestId.current;
    setLoading(true);
    setError('');
    try {
      const next = await api.constructionReport(selectedModelId || undefined);
      if (activeRequest !== requestId.current) return;
      setReport(next);
      if (!selectedModelId) setAvailableModels(next.models);
    } catch (reason) {
      if (activeRequest === requestId.current) setError(messageFrom(reason));
    } finally {
      if (activeRequest === requestId.current) setLoading(false);
    }
  }, [api, modelVersionId]);

  useEffect(() => {
    void refresh();
    const interval = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, 60_000);
    return () => {
      requestId.current += 1;
      window.clearInterval(interval);
    };
  }, [refresh]);

  async function download(format: 'html' | 'details' | 'xlsx') {
    setDownloading(format);
    setDownloadError('');
    try {
      let blob: Blob;
      let filename: string;
      if (format === 'xlsx' && modelVersionId) {
        const takeoff = await api.latestTakeoffRun(modelVersionId);
        if (!takeoff.run_id) {
          throw new Error('Este modelo todavía no tiene un takeoff. Abre el módulo BIM, importa el IFC y espera a que termine el cálculo del presupuesto.');
        }
        if (takeoff.status !== 'completed' && takeoff.status !== 'completed_with_warnings') {
          throw new Error(`El takeoff ${takeoff.run_id} sigue en estado ${takeoff.status}; no se descargará un presupuesto vacío.`);
        }
        if (takeoff.budget_line_count === 0) {
          throw new Error(`El takeoff ${takeoff.run_id} no generó partidas de presupuesto. Revisa el ruleset y el resultado del cálculo en el módulo BIM.`);
        }
        blob = await api.downloadTakeoffReport(takeoff.run_id);
        filename = `presupuesto-takeoff-${takeoff.run_id}.xlsx`;
      } else {
        blob = await api.downloadConstructionReport(format, modelVersionId || undefined);
        const extension = format === 'xlsx' ? 'xlsx' : 'html';
        const prefix = format === 'details' ? 'detalle-construccion' : 'informe-construccion';
        filename = `${prefix}-${new Date().toISOString().replace(/[:.]/g, '-')}.${extension}`;
      }
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = filename;
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    } catch (reason) {
      setDownloadError(messageFrom(reason));
    } finally {
      setDownloading(null);
    }
  }

  return (
    <section className="construction-report-page">
      <header className="construction-report-heading">
        <div>
          <p className="eyebrow">AGENTE DE INFORMES · DATOS DE PLATAFORMA</p>
          <h1>Informe de proyecto y avance</h1>
          <p>Consolidado verificable de modelos BIM, materiales, inventario, finanzas y operación.</p>
        </div>
        <div className="report-download-actions">
          <button className="button button-secondary" type="button" onClick={() => void refresh()} disabled={loading}>
            {loading ? 'Actualizando…' : 'Actualizar datos'}
          </button>
          <button className="button button-secondary" type="button" onClick={() => void download('html')} disabled={downloading !== null}>
            {downloading === 'html' ? 'Preparando propuesta…' : 'Descargar propuesta HTML'}
          </button>
          <button className="button button-secondary" type="button" onClick={() => void download('details')} disabled={downloading !== null}>
            {downloading === 'details' ? 'Preparando detalle…' : 'Descargar detalle HTML'}
          </button>
          <button className="button button-primary" type="button" onClick={() => void download('xlsx')} disabled={downloading !== null}>
            {downloading === 'xlsx' ? 'Preparando Excel…' : modelVersionId ? 'Descargar presupuesto BIM' : 'Descargar Excel del tenant'}
          </button>
        </div>
      </header>

      <div className="report-filter-row">
        <label htmlFor="construction-report-model">Alcance del informe</label>
        <select
          id="construction-report-model"
          value={modelVersionId}
          onChange={(event) => setModelVersionId(event.target.value)}
          disabled={loading && availableModels.length === 0}
        >
          <option value="">Cartera completa del tenant</option>
          {availableModels.map((model) => (
            <option key={model.id} value={model.id}>{model.model_key} · {model.version}</option>
          ))}
        </select>
        <span>El contenido se vuelve a consultar al actualizar o descargar.</span>
      </div>

      {error && <div className="module-error" role="alert"><span>{error}</span><button type="button" onClick={() => void refresh()}>Reintentar</button></div>}
      {downloadError && <p className="report-download-error" role="alert">{downloadError}</p>}
      {loading && !report ? <div className="module-loading">El agente está reuniendo los datos actuales del tenant…</div> : null}
      {!loading && !report && !error ? <div className="module-empty"><strong>No hay datos para el informe</strong><p>Verifica la conexión de la API y vuelve a intentar.</p></div> : null}
      {report && (
        <>
          {report.summary.model_count === 0 && (
            <div className="module-empty">
              <strong>Este tenant no tiene modelos IFC vinculados al informe.</strong>
              <p>Importa el IFC en «Modelos IFC» y vuelve aquí para generar metrados y costos.</p>
            </div>
          )}
          <div className="report-snapshot-line">
            <span className="report-live-dot" /> Instantánea: {showDate(report.generated_at)}
            <span>{report.agent.mode}</span>
          </div>
          <div className="report-kpi-grid">
            <article><span>Modelos BIM</span><strong>{integerFormat.format(report.summary.model_count)}</strong><small>Incluidos en el alcance seleccionado</small></article>
            <article><span>Registros IFC totales</span><strong>{integerFormat.format(report.summary.ifc_entity_count)}</strong><small>Incluyen elementos, geometría, relaciones y propiedades · {integerFormat.format(report.summary.space_count)} espacios</small></article>
            <article><span>Selecciones de material en plataforma</span><strong>{integerFormat.format(report.summary.material_assignment_count)}</strong><small>{integerFormat.format(report.summary.not_applicable_count)} marcados «No aplica»</small></article>
            <article><span>Artículos de inventario</span><strong>{integerFormat.format(report.summary.inventory_item_count)}</strong><small>Existencias por unidad, sin valoración monetaria</small></article>
          </div>

          <section className="report-agent-summary">
            <div><p className="eyebrow">LECTURA EJECUTIVA</p><h2>{report.agent.name}</h2></div>
            <p>El corte contiene {integerFormat.format(report.summary.model_count)} modelos, {integerFormat.format(report.summary.ifc_entity_count)} registros IFC totales y {integerFormat.format(report.summary.material_assignment_count)} selecciones de material registradas en la plataforma. Los registros IFC incluyen elementos, geometría, relaciones y propiedades. Los importes contables se informan a nivel tenant: no se atribuyen al modelo ni a etapas sin una relación registrada.</p>
          </section>

          <div className="report-content-grid">
            <section className="report-panel">
              <div className="report-section-heading"><div><p className="eyebrow">GEMELO DIGITAL</p><h2>Composición IFC</h2></div><span>{integerFormat.format(report.entity_types.length)} tipos</span></div>
              <EntityChart rows={report.entity_types} />
              <DataTable><thead><tr><th>Tipo</th><th>Cantidad</th><th>Modelo</th></tr></thead><tbody>
                {report.entity_types.slice(0, 30).map((row) => {
                  const model = report.models.find((item) => item.id === row.model_version_id);
                  return <tr key={`${row.model_version_id}-${row.entity_type}`}><td>{row.entity_type}</td><td>{integerFormat.format(row.entity_count)}</td><td>{model?.model_key ?? '—'}</td></tr>;
                })}
                {!report.entity_types.length && <tr><td colSpan={3}>Sin elementos IFC registrados.</td></tr>}
              </tbody></DataTable>
            </section>

            <section className="report-panel">
              <div className="report-section-heading"><div><p className="eyebrow">CALIDAD OPENBIM</p><h2>Materiales y validaciones</h2></div></div>
              <div className="report-inline-metrics">
                <div><span>Selecciones de material</span><strong>{integerFormat.format(report.data_quality.material_selection_rows)}</strong></div>
                <div><span>Sin observación de precio</span><strong>{integerFormat.format(report.data_quality.selected_materials_without_quote)}</strong></div>
                <div><span>Resultados IDS</span><strong>{integerFormat.format(report.ids_statuses.reduce((sum, row) => sum + row.result_count, 0))}</strong></div>
              </div>
              <DataTable><thead><tr><th>Modelo</th><th>Estado IDS</th><th>Resultados</th></tr></thead><tbody>
                {report.ids_statuses.map((row) => {
                  const model = report.models.find((item) => item.id === row.model_version_id);
                  return <tr key={`${row.model_version_id}-${row.status}`}><td>{model?.model_key ?? '—'}</td><td>{row.status}</td><td>{integerFormat.format(row.result_count)}</td></tr>;
                })}
                {!report.ids_statuses.length && <tr><td colSpan={3}>No hay validaciones IDS registradas para este alcance.</td></tr>}
              </tbody></DataTable>
            </section>
          </div>

          <section className="report-panel">
            <div className="report-section-heading"><div><p className="eyebrow">TRAZABILIDAD</p><h2>Selecciones de material y precios de referencia</h2></div><span>{integerFormat.format(report.material_selections.length)} elementos</span></div>
            <p className="report-disclaimer">Los precios provienen de cotizaciones/importaciones fechadas; no son compras ejecutadas. Sin metrado compatible no se calcula un costo total.</p>
            <DataTable><thead><tr><th>Modelo</th><th>GlobalId</th><th>Material</th><th>Unidad</th><th>Precio</th><th>Fuente y fecha</th></tr></thead><tbody>
              {report.material_selections.slice(0, 250).map((row, index) => (
                <tr key={`${row.model_key}-${row.element_global_id}-${index}`}>
                  <td>{row.model_key}</td><td className="report-code">{row.element_global_id}</td>
                  <td>{row.not_applicable ? 'No aplica' : row.material_name ?? 'Sin seleccionar'}</td>
                  <td>{row.material_unit ?? '—'}</td>
                  <td>{showAmount(row.quote_unit_price, row.quote_currency)}</td>
                  <td>{row.quote_source_name ? `${row.quote_source_name} · ${showDate(row.quote_observed_on)}` : 'Sin cotización'}</td>
                </tr>
              ))}
              {!report.material_selections.length && <tr><td colSpan={6}>No hay selecciones de material guardadas para este alcance.</td></tr>}
            </tbody></DataTable>
            {report.material_selections.length > 250 && <p className="report-table-footnote">La vista muestra 250 filas; el Excel incluye hasta 5.000 selecciones.</p>}
          </section>

          <div className="report-content-grid">
            <section className="report-panel">
              <div className="report-section-heading"><div><p className="eyebrow">ABASTECIMIENTO</p><h2>Inventario disponible</h2></div></div>
              <p className="report-disclaimer">Las existencias se muestran por unidad; no se suman unidades distintas ni se valoran sin costo unitario.</p>
              <DataTable><thead><tr><th>SKU</th><th>Artículo</th><th>Existencia</th><th>Unidad</th></tr></thead><tbody>
                {report.inventory.slice(0, 150).map((row) => <tr key={row.sku}><td>{row.sku}</td><td>{row.name}</td><td>{row.stock_quantity}</td><td>{row.unit}</td></tr>)}
                {!report.inventory.length && <tr><td colSpan={4}>No hay artículos de inventario registrados.</td></tr>}
              </tbody></DataTable>
            </section>
            <section className="report-panel">
              <div className="report-section-heading"><div><p className="eyebrow">FINANZAS</p><h2>Documentos y pagos</h2></div></div>
              <p className="report-disclaimer">Totales del tenant sin vínculo verificable a proyecto o etapa.</p>
              <DataTable><thead><tr><th>Dirección</th><th>Moneda</th><th>Estado</th><th>Docs.</th><th>Total</th><th>Saldo</th></tr></thead><tbody>
                {report.financials.map((row, index) => <tr key={`${row.currency}-${row.direction}-${row.lifecycle_status}-${index}`}><td>{row.direction}</td><td>{row.currency}</td><td>{row.lifecycle_status}</td><td>{integerFormat.format(row.document_count)}</td><td>{showAmount(row.total_amount, row.currency)}</td><td>{showAmount(row.balance_amount, row.currency)}</td></tr>)}
                {!report.financials.length && <tr><td colSpan={6}>Sin documentos financieros.</td></tr>}
              </tbody></DataTable>
              <div className="report-payment-list">{report.payments.map((row, index) => <div key={`${row.currency}-${row.direction}-${row.status}-${index}`}><span>{row.direction} · {row.status} · {row.payment_count} pagos</span><strong>{showAmount(row.amount, row.currency)}</strong></div>)}</div>
            </section>
          </div>

          <section className="report-panel report-budget-panel">
            <div className="report-section-heading">
              <div><p className="eyebrow">METRADOS Y COSTEO BIM</p><h2>Losas y presupuesto preliminar</h2></div>
              <span>{integerFormat.format(report.bim_quantities.length)} losas · {showQuantity(String(totalSlabVolume))} m³</span>
            </div>
            <p className="report-disclaimer">
              Área y volumen preliminares desde propiedades IFC. Los subtotales solo incluyen cotizaciones de proveedor vigentes con unidad compatible; no representan el presupuesto total ni una aprobación de compra.
            </p>
            <div className="report-inline-metrics">
              <div><span>Metrados de losas</span><strong>{integerFormat.format(report.bim_quantities.length)}</strong></div>
              <div><span>Volumen preliminar total</span><strong>{showQuantity(String(totalSlabVolume))} m³</strong></div>
              <div>
                <span>Subtotal de cotizaciones vigentes</span>
                <strong>
                  {Object.entries(report.material_budget.priced_subtotal_by_currency).length
                    ? Object.entries(report.material_budget.priced_subtotal_by_currency)
                      .map(([currency, amount]) => showAmount(amount, currency)).join(' · ')
                    : 'Sin cotizaciones compatibles'}
                </strong>
              </div>
            </div>
            <DataTable><thead><tr><th>Elemento</th><th>Sistema</th><th>Área m²</th><th>Espesor m</th><th>Volumen m³</th><th>Estado</th></tr></thead><tbody>
              {report.bim_quantities.map((row, index) => (
                <tr key={`${row.element_global_id ?? 'slab'}-${index}`}>
                  <td>{row.element_name || row.element_global_id || 'Losa IFC'}</td>
                  <td>{row.system_type}</td>
                  <td>{showQuantity(row.area_m2)}</td>
                  <td>{showQuantity(row.thickness_m, 2)}</td>
                  <td>{showQuantity(row.volume_m3)}</td>
                  <td>{budgetStatusLabel(row.status)}</td>
                </tr>
              ))}
              {!report.bim_quantities.length && <tr><td colSpan={6}>No se encontraron losas con huella y espesor BIM para este alcance.</td></tr>}
            </tbody></DataTable>
            <div className="report-section-heading report-budget-subheading">
              <div><p className="eyebrow">COTIZACIONES VINCULADAS</p><h2>Detalle de partidas valorizables</h2></div>
              <span>{integerFormat.format(report.material_budget.line_count)} partidas</span>
            </div>
            <DataTable><thead><tr><th>Elemento</th><th>Material</th><th>Cantidad</th><th>Precio unitario</th><th>Subtotal</th><th>Moneda</th><th>Fuente y vigencia</th><th>Estado</th></tr></thead><tbody>
              {report.material_budget.lines.slice(0, 300).map((row, index) => (
                <tr key={`${row.element_global_id ?? 'line'}-${row.material_code ?? 'material'}-${index}`}>
                  <td className="report-code">{row.element_global_id || '—'}</td>
                  <td>{row.material_name || row.material_code || 'Sin material'}</td>
                  <td>{showQuantity(row.quantity)} {row.unit ?? ''}</td>
                  <td>{showAmount(row.unit_price, row.currency)}</td>
                  <td>{showAmount(row.line_total, row.currency)}</td>
                  <td>{row.currency ?? '—'}</td>
                  <td>{row.source_name || 'Sin fuente'} · {row.region_code || 'Región no indicada'} · {showDate(row.observed_on)} · vigente hasta {row.valid_until || 'sin confirmar'}</td>
                  <td>{budgetStatusLabel(row.status)}</td>
                </tr>
              ))}
              {!report.material_budget.lines.length && <tr><td colSpan={8}>Aún no hay materiales seleccionados con metrado y cotización en este alcance.</td></tr>}
            </tbody></DataTable>
            {report.material_budget.lines.length > 300 && <p className="report-table-footnote">La vista muestra 300 partidas; el Excel conserva el detalle completo.</p>}
          </section>

          <div className="report-content-grid">
            <section className="report-panel">
              <div className="report-section-heading"><div><p className="eyebrow">OPERACIÓN</p><h2>Órdenes y costos reportados</h2></div></div>
              <DataTable><thead><tr><th>Estado</th><th>Órdenes</th><th>Costo reportado</th></tr></thead><tbody>
                {report.maintenance.map((row) => <tr key={row.status}><td>{row.status}</td><td>{integerFormat.format(row.order_count)}</td><td>{showAmount(row.reported_cost_cop, 'COP')}</td></tr>)}
                {!report.maintenance.length && <tr><td colSpan={3}>No hay órdenes operativas registradas.</td></tr>}
              </tbody></DataTable>
            </section>
            <section className="report-panel report-stage-panel">
              <div className="report-section-heading"><div><p className="eyebrow">PLANIFICACIÓN</p><h2>Etapas, costos y cumplimiento</h2></div><span className="report-status-missing">Sin configurar</span></div>
              <p>No se inventan cronogramas ni porcentajes. La plataforma todavía no registra etapas planificadas, fechas ni costos reales asociados al modelo; por eso el Excel deja estos importes en blanco y detalla la brecha.</p>
            </section>
          </div>

          <section className="report-gap-panel">
            <p className="eyebrow">COBERTURA Y PRÓXIMOS DATOS</p><h2>Qué falta para un costo y avance por proyecto confiables</h2>
            <div>{report.data_quality.data_gaps.map((gap) => <article key={gap.area}><strong>{gap.area}</strong><p>{gap.detail}</p></article>)}</div>
          </section>
        </>
      )}
    </section>
  );
}
