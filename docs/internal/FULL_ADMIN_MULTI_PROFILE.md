# Administrador completo (multi-perfil)

Documentación técnica del onboarding de administradores con perfiles de
**laboratorio** y **veterinario**, modos de trabajo y promoción vía Django Admin.

Fecha: diciembre 2026. Steps afectados: **01** (auth/roles), **02** (perfil MV),
**03** (protocolos a nombre propio), **16** (lab staff unificado).

---

## Resumen

| Pieza | Comportamiento |
|-------|----------------|
| Identidad | `User.role = ADMIN` (canónico) |
| Perfiles | `LaboratoryStaff` y/o `Veterinarian` OneToOne al mismo User |
| Capacidades | `can_act_as_veterinarian`, `has_*_profile`, `is_lab_staff` (admin ya era lab) |
| Wizard app | Crear admin nuevo **o** completar perfiles faltantes de un admin existente |
| Promoción lab→admin | Solo acción Django Admin (no crea Vet) |
| UX | Session `active_work_mode`: `admin` / `lab` / `vet` |

El perfil veterinario del admin se crea **habilitado** (`is_verified=True`),
sin cola de aprobación, pero con datos completos (sin shortcuts de campos).

---

## Flujos

```mermaid
flowchart LR
  Wizard[Wizard admin completo]
  Wizard -->|nuevo| Full[ADMIN + Lab + Vet]
  Wizard -->|existente ADMIN| Fill[Completar perfiles faltantes]
  DjAdmin[Django Admin promote]
  DjAdmin -->|PERSONAL_LAB| RoleAdmin[role ADMIN]
  RoleAdmin --> Fill
  Mode[active_work_mode]
  Mode --> Dash[Dashboard por modo]
  Mode --> Proto[Create protocolo propio o lab a nombre de otro]
```

---

## Archivos clave

| Área | Ruta |
|------|------|
| Modos / capacidades | `src/accounts/work_modes.py` |
| Servicio onboarding | `src/accounts/services/full_admin_onboarding.py` |
| Form | `src/accounts/forms_full_admin.py` |
| Vistas | `src/accounts/views_full_admin.py` |
| Mixins | `src/accounts/mixins.py` (`can_act_as_veterinarian`) |
| Admin action | `src/accounts/admin.py` → `promote_to_administrator` |
| Context | `config.context_processors.work_mode` |
| Tests | `src/accounts/tests_full_admin_onboarding.py` |

URLs:

- `/accounts/admin/full-onboarding/` → `accounts:create_full_administrator`
- `/accounts/work-mode/` (POST) → `accounts:switch_work_mode`

---

## Verificación

```bash
make test-with-sqlite ARGS="accounts.tests_full_admin_onboarding"
```

---

## Fuera de alcance (follow-up)

- Promoción lab→admin desde la UI de la app (solo Django Admin hoy)
- Promover veterinarios externos a admin
- Refactor total a multi-rol en `User.role`
