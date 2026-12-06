# Protocol billing («Facturar a»)

Documentación técnica de la sección de facturación del protocolo
(`ProtocolBilling`), desplegada sobre el flujo existente de **Step 03**
(envío de protocolos), **Step 06** (informe HTML + PDF) y relacionada con
**Step 07** (órdenes de trabajo; sync pendiente).

Fecha: diciembre 2026.

---

## Resumen funcional

| Capa | Comportamiento |
|------|----------------|
| **Modelo** | `ProtocolBilling` OneToOne con `Protocol` (`related_name="billing"`) |
| **Campos** | `full_name`, `cuil_cuit`, `address`, `email`, `phone` (todos required) |
| **Defaults** | Perfil del veterinario comitente (`billing_defaults_from_veterinarian`) |
| **Alta / edición** | Formulario de protocolo (vet y carga lab); editable si factura otra persona/institución |
| **Expediente** | Card «Facturar a» en detalle + impresión del navegador (`print-card`) |
| **Informe** | Visible en detalle HTML del informe y en metadatos del PDF institucional |
| **Snapshot** | No muta el perfil del veterinario; es dato del protocolo |

«Facturar a» forma parte del expediente visible e imprimible, no es solo un
campo de formulario.

---

## Relación con los steps 01–19

| Step | Módulo | Impacto |
|------|--------|---------|
| **02** | Perfiles de veterinario | Fuente de defaults (nombre, CUIL/CUIT, domicilio, email, teléfono) |
| **03** | Envío de protocolos | Modelo + formularios create/edit + detalle/impresión |
| **06** | Generación de informes | Bloque en `reports/detail.html` + `ReportPDFBuilder` |
| **07** | Órdenes de trabajo | **Fuera de alcance actual**: OT sigue con `billing_name` / `cuit_cuil` propios; follow-up: prefill desde `protocol.billing` |
| 04–05, 08–19 | — | Sin cambio de comportamiento |

Planning histórico (archivo):

- [`step-03-protocol-submission.md`](archive/planning/main-project-docs/steps/step-03-protocol-submission.md)
- [`step-06-report-generation.md`](archive/planning/main-project-docs/steps/step-06-report-generation.md)
- [`step-07-work-orders.md`](archive/planning/main-project-docs/steps/step-07-work-orders.md)

Estado vivo: [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md).

---

## Modelo de datos

```text
Protocol 1 ── 1 ProtocolBilling
                 full_name, cuil_cuit, address, email, phone
                 created_at, updated_at
```

Definición: `src/protocols/models.py` → `ProtocolBilling`.

Migraciones:

| Migración | Rol |
|-----------|-----|
| `protocols.0026_protocol_billing` | Schema (`ProtocolBilling`) |
| `protocols.0027_backfill_protocol_billing` | Data: crea billing para protocolos existentes con defaults del vet (campos vacíos si el perfil estaba incompleto) |

---

## Helpers

Módulo: `src/protocols/billing.py`

| Función | Uso |
|---------|-----|
| `billing_defaults_from_veterinarian(vet)` | Dict `full_name` / `cuil_cuit` / `address` / `email` / `phone` |
| `billing_form_data_from_veterinarian(vet)` | Mismo mapeo con keys `billing_*` (tests / POST) |
| `save_protocol_billing(protocol, cleaned_data)` | `update_or_create` del snapshot |

Dirección: `veterinarian.address.get_full_address()` si existe `Address`; si no, `""`.

---

## Formularios y vistas

### Mixin

`ProtocolBillingFormMixin` en `src/protocols/forms.py`:

- Registra los cinco campos required con widgets alineados al resto del form
- Prefill desde vet (create) o desde `protocol.billing` / vet (edit legacy)

Incluido en:

- `CytologyProtocolForm`
- `HistopathologyProtocolForm`
- `ProtocolEditForm` (crea billing si faltaba)

### Vistas

| Vista | Comportamiento |
|-------|----------------|
| Create vet | `get_form_kwargs` pasa `veterinarian` del usuario |
| Create lab (punto 7) | Pasa `selected_veterinarian` de sesión |
| Edit | Guarda billing junto al protocolo; queryset con `select_related("billing")` |
| Detail | `select_related("billing")`; card estructural |
| Report detail | `select_related("protocol__billing")` |

Aviso UI (create/edit):

> Los datos se prellenan con el perfil del veterinario. Modifíquelos si la
> facturación corresponde a otra persona o institución.

---

## Superficies de presentación

### 1. Detalle e impresión del protocolo

Plantilla: `protocols/protocol_detail.html`

- Card **Facturar a** con clase `print-card` (misma columna que animal / clínica / muestra)
- Incluida en **Imprimir protocolo** (`window.print`); no lleva `no-print`
- Si no hay billing (legado raro post-migración): la card no se renderiza

### 2. Informe — pantalla

Plantilla: `protocols/reports/detail.html`

Dentro de «Información del Protocolo»: nombre, CUIL/CUIT, domicilio, email, teléfono.

### 3. Informe — PDF institucional

- `ReportPDFContext.billing_lines: tuple[str, ...]`
- `build_report_context()` → `_build_billing_lines(protocol)`
- Render en el header de metadatos después de la línea del MV comitente
- Sin billing: se omite el bloque (no rompe generación)

Ver también: [`reports/pdf-template-spec.md`](reports/pdf-template-spec.md).

---

## Admin

`ProtocolBillingInline` (StackedInline, `max_num=1`, sin delete) en
`ProtocolAdmin.get_inlines()`.

---

## Fuera de alcance (follow-up)

- Prefill / sync de `WorkOrder.billing_name` y `cuit_cuil` desde `protocol.billing`
- Condición IVA u otros campos de OT
- Mutar el perfil del veterinario al editar «Facturar a»

---

## Tests

Archivo principal: `src/protocols/tests_protocol_billing.py`

Cobertura:

- Defaults desde perfil
- Validación required en create
- Override al crear / actualizar en edit
- Detail + marcadores de impresión (`print-card`, sin `no-print` en la card)
- Report HTML + `billing_lines` + generación PDF

También actualizados: forms create, lab create, age/breed, roadmap 8–9–10.

```bash
make manage ARGS="migrate protocols"
make test-with-sqlite ARGS="protocols.tests_protocol_billing protocols.test_lab_protocol_create"
```

---

## Guías de usuario

| Guía | Qué documenta |
|------|----------------|
| [Enviar protocolos](../user-guides/veterinarians/submitting-protocols.md) | Sección Facturar a + impresión |
| [Recibir muestras](../user-guides/lab-staff/receiving-samples.md) | Impresión + prefill en carga lab |
| [Órdenes de trabajo](../user-guides/veterinarians/creating-work-orders.md) | Nota: OT aún no toma datos de `ProtocolBilling` |
| [Viaje de la muestra](../workflows/complete-sample-journey.md) | Alta con Facturar a en etapa 1 |

Changelog: entrada en `[Unreleased]` → Changed.

---

## Diagrama

```mermaid
flowchart LR
  VetProfile[Veterinarian_Address] -->|defaults| Form[create_edit_forms]
  Form --> Protocol
  Form --> Billing[ProtocolBilling]
  Billing --> Detail[protocol_detail_print]
  Billing --> ReportHTML[report_detail_html]
  Billing --> ReportPDF[ReportPDFBuilder]
```

---

## Archivos clave

| Área | Ruta |
|------|------|
| Modelo | `src/protocols/models.py` |
| Helpers | `src/protocols/billing.py` |
| Forms | `src/protocols/forms.py` |
| Views | `src/protocols/views.py`, `views_reports.py` |
| PDF | `src/protocols/services/report_pdf_builder.py` |
| Admin | `src/protocols/admin.py` |
| Tests | `src/protocols/tests_protocol_billing.py` |
| Migraciones | `0026_protocol_billing`, `0027_backfill_protocol_billing` |
