# Matriz de licencias y dependencias

Revisión de los archivos `LICENSE` y manifiestos de los commits identificados en [INVENTARIO_REPOSITORIOS.md](./INVENTARIO_REPOSITORIOS.md). No se incorporó código de terceros.

| Repositorio | Licencia declarada | Copyright en LICENSE | Dependencias/stack observado | Implicación si se reutiliza |
|---|---|---|---|---|
| HyperFrame | MIT | Cândido Alfredo Carvalho de Lucena Filho, 2026 | TypeScript; paquete engine privado, cero dependencias runtime declaradas; TypeScript/Vitest de desarrollo | Si se copia o redistribuye código, conservar copyright y texto MIT, documentar archivos derivados y fijar versión/commit. Revisar además normas y validación; MIT no valida resultados. |
| etacad | MIT | Kevin Axel T., 2024 | Python; attrs y ezdxf | Conservar avisos MIT; reconciliar unidades, entidades, capas y versiones de ezdxf. |
| rebardxf | MIT | Jesús Murgas, 2026 | Python >=3.11; ezdxf; extras API, AutoCAD y pruebas | Conservar avisos MIT; revisar extras y librerías transitivas, aislamiento de la API opcional y limitaciones DXF declaradas. |

## Dependencias del producto inspeccionado

- Backend: FastAPI, IfcOpenShell, ezdxf, SQLAlchemy y PostgreSQL/Redis en la configuración de desarrollo.
- Frontend BIM: TypeScript/Vite, `web-ifc` y `three`.
- Por tanto, ezdxf/IfcOpenShell ya existen como dependencias del sistema; esto **no** significa que etacad o rebardxf estén instalados ni integrados.
- HyperFrame usa TypeScript pero es una aplicación/engine con arquitectura y modelo de dominio propios; su compatibilidad de lenguaje no equivale a compatibilidad de contrato.

## Condiciones antes de incorporar código

1. Mantener el aviso MIT en cada distribución que incluya código de esos proyectos; conservar licencias upstream en el paquete entregado.
2. Fijar SHA, versión, dependencias exactas y SBOM; revisar vulnerabilidades y licencias transitivas.
3. Documentar el origen por archivo y las modificaciones.
4. No copiar fórmulas normativas de Brasil como si fueran NSR/RNE; revisar textos oficiales y ediciones por jurisdicción.
5. Solicitar aprobación antes de añadir dependencias, módulos o cambiar archivos existentes.

En esta auditoría no se instalaron dependencias ni se redistribuyó código externo. La licencia MIT no incluye garantía de cálculo, seguridad, idoneidad ni certificación.
