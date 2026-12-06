# Protocolos — técnica/coloración opcionales y códigos temporales cortos

## Contexto (Dic 2026)

Peticiones de administradores:

1. Sacar la obligatoriedad de técnica / tipo de tinción en formularios cito/histo.
2. Acortar el código temporal sin perder tipo, fecha ni correlativo; mantener prefijo `TMP-` como confirmación visual.

## 1. Técnica y coloración opcionales

### Campos

| Campo | Modelo | Antes | Ahora |
|-------|--------|-------|--------|
| Técnica utilizada (muestreo cito) | `CytologySample.technique_used` | Obligatoria (`*`) | Opcional (`blank=True`) |
| Técnica de coloración (slides) | `Slide.tecnica_coloracion` | Default forzado en UI | Opcional; vacío permitido |

Migración: `protocols.0025_optional_technique_and_staining` (estado Django; columna sigue `NOT NULL` con `default=""`).

### UI / PDF

- Formularios de alta/edición cito: sin asterisco en técnica.
- Registro de portaobjetos HP/CT: coloración con placeholder «Opcional».
- PDF: línea «Tinción realizada…» solo si hay técnicas cargadas.

### Verificación

```bash
make manage ARGS="migrate protocols"
make test-with-sqlite ARGS="protocols.tests.CytologyProtocolFormTest.test_cytology_form_technique_optional"
```

## 2. Código temporal más corto (opción B)

### Formato

| | Ejemplo |
|--|---------|
| Antes | `TMP-CT-20261205-001` |
| Ahora | `TMP-CT-261205-001` |

Patrón: `TMP-{CT\|HP}-{YYMMDD}-{NNN}`

- Se conserva `TMP-` (señal visual de temporal).
- Fecha en 6 dígitos (`%y%m%d`).
- Correlativo diario sin cambios (`TemporaryCodeCounter`).

Códigos ya emitidos con formato largo **no se reescriben**; solo aplica a nuevos.

### Archivos

- `protocols/models.py` — `TemporaryCodeCounter.get_next_number()`
- `protocols/admin.py` — preview del contador

### Commit

- `441e74b` — optional techniques + shorten temp codes
