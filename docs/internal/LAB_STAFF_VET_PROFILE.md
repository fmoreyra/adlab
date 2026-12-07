# Personal de lab + perfil veterinario

Documentación técnica del onboarding que vincula un perfil **Veterinarian**
a un usuario de personal de laboratorio existente, sin cambiar `User.role`.

Fecha: diciembre 2026. Steps: **01** (capacidades), **02** (perfil MV),
**03** (protocolos a nombre propio), **16** (lab staff).

Relacionado: [`FULL_ADMIN_MULTI_PROFILE.md`](FULL_ADMIN_MULTI_PROFILE.md)
(mismo patrón de perfiles OneToOne + `active_work_mode`, pero el rol canónico
sigue siendo `PERSONAL_LAB` / `HISTOPATOLOGO`).

---

## Resumen

| Pieza | Comportamiento |
|-------|----------------|
| Identidad | `User.role` = `PERSONAL_LAB` o `HISTOPATOLOGO` (no pasa a ADMIN) |
| Perfiles | `LaboratoryStaff` (ya existe) + `Veterinarian` OneToOne al mismo User |
| Capacidades | `can_act_as_veterinarian` incluye lab/histo con perfil Vet |
| Wizard | Self-service desde dashboard lab **o** admin elige staff pendiente |
| UX | Session `active_work_mode`: `lab` / `vet` (switcher + CTA en dashboard) |

El Veterinarian se crea **habilitado** (`is_verified=True`), sin cola de
aprobación (personal interno de confianza).

Ownership de protocolos/informes usa `can_act_as_veterinarian` +
`veterinarian_profile` (no el rol `VETERINARIO`). En modo **Veterinario**
pueden crear, listar («Mis Protocolos»), editar/enviar borradores propios y
ver acciones de comitente en el detalle.

---

## Flujos

```mermaid
flowchart LR
  LabUser[PERSONAL_LAB / HISTO]
  LabUser --> CTA[CTA dashboard lab]
  CTA --> Wizard[Vista completar Vet]
  Admin[ADMIN] --> Wizard
  Wizard --> Linked[User + LabStaff + Vet]
  Linked --> Modes[modos lab / vet]
  Modes --> VetDash[Dashboard veterinario]
```

URLs:

- `/accounts/lab-staff/veterinarian-profile/` → `accounts:complete_lab_staff_veterinarian`
- `/accounts/work-mode/` (POST) → `accounts:switch_work_mode` (ya existente)

---

## Archivos clave

| Área | Ruta |
|------|------|
| Capacidades | `src/accounts/work_modes.py` |
| Servicio | `src/accounts/services/lab_staff_vet_onboarding.py` |
| Form | `src/accounts/forms_lab_staff_vet.py` |
| Vista | `src/accounts/views_lab_staff_vet.py` |
| Template | `src/accounts/templates/accounts/complete_lab_staff_veterinarian.html` |
| Mixins | `src/accounts/mixins.py` (`VeterinarianProfileCompleteMixin`) |
| Dashboard lab | `src/pages/templates/pages/dashboard_lab_staff.html` |
| Tests | `src/accounts/tests_lab_staff_vet_onboarding.py` |

---

## Verificación

```bash
make test-with-sqlite ARGS="accounts.tests_lab_staff_vet_onboarding"
```

---

## Fuera de alcance (follow-up)

- Crear Vet automáticamente en el alta de lab staff (hoy es paso aparte)
- Forzar matrícula veterinaria obligatoria
- Multi-rol nativo en `User.role`
