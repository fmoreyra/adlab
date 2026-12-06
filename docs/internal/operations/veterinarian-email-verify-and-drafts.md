# Registro MV — verificación de email y borradores sin habilitación

## Contexto (Dic 2026)

Peticiones de administradores sobre el onboarding de veterinarios externos:

1. El click del link de verificación a veces no dejaba la cuenta usable.
2. Sin habilitación admin (`Veterinarian.is_verified`) no podían cargar protocolos ni siquiera como borrador.

## 1. Verificación de email (activar cuenta)

### Comportamiento esperado

1. Registro → User con `is_active=False`, `email_verified=False`
2. Email con link `/accounts/verify-email/<token>/`
3. **No requiere estar logueado**
4. Tras verificar → `email_verified=True`, `is_active=True`, lockout reseteado
5. Login → completar perfil → esperar habilitación admin para **enviar** protocolos

### Cambios

| Antes | Ahora |
|-------|--------|
| GET al link verificaba y activaba de una | GET muestra confirmación; **POST** activa |
| `verify_email()` solo marcaba email | También pone `is_active=True` y `failed_login_attempts=0` |
| Colisión `username`/email → 500 | Transacción + error de formulario |

Motivo del POST: filtros de correo (prefetch GET) podían consumir el token antes del usuario.

### Archivos clave

- `accounts/models.py` — `User.verify_email()`
- `accounts/views.py` — `VerifyEmailView` (GET confirm / POST activate)
- `accounts/templates/accounts/verify_email_confirm.html`
- `accounts/forms.py` / `views.py` — creación atómica User/perfil

### Commits

- `bc0cd91` — rollback en conflicto de username/email
- `9e12ac8` — harden verify + borradores sin aprobación

## 2. Borradores sin habilitación admin

### Regla de negocio

| Acción | ¿Requiere `is_verified`? |
|--------|--------------------------|
| Crear / editar protocolo en **borrador** | No (perfil completo sí) |
| **Enviar** protocolo (SUBMITTED) | Sí |
| Aparecer en búsqueda lab (punto 7) | Sí |

### Implementación

- Creación HP/CT / select-type: `VeterinarianProfileCompleteMixin`
- Submit: chequeo `is_verified` en `ProtocolSubmitView` (+ mixin de aprobación donde aplique)
- Pantalla pendiente: texto actualizado (borradores OK; envío bloqueado)

### Prueba manual

Ver [VETERINARIAN_APPROVAL_TESTING.md](../VETERINARIAN_APPROVAL_TESTING.md) (sección actualizada).

```bash
make test-with-sqlite ARGS="accounts.tests.EmailVerificationTest accounts.test_veterinarian_approval.VeterinarianApprovedMixinTest"
```
