# Internal Documentation - Laboratory System

This directory contains technical documentation for developers, DevOps engineers, and system administrators working on the Laboratory Management System.

---

## 📚 Documentation Index

### 🚀 Getting Started

- [**README.md**](README.md) - Comprehensive project overview and setup instructions
- [**IDE_SETUP.md**](IDE_SETUP.md) - IDE configuration and development environment setup
- [**REORGANIZATION_SUMMARY.md**](REORGANIZATION_SUMMARY.md) - Documentation structure and organization

### ⚙️ Setup & Configuration

- [**setup/**](setup/) - Initial project setup guides
  - Development environment setup
  - Database configuration
  - Docker setup
  - Prerequisites and dependencies

- [**configuration/**](configuration/) - System configuration guides
  - Email configuration
  - Storage and backup configuration
  - Environment variables
  - Security settings

### 🚢 Deployment

- [**deployment/**](deployment/) - Production deployment documentation
  - Production deployment guide
  - Deployment strategies
  - Static files configuration
  - SSL/TLS setup
  - Gunicorn and Nginx configuration
  - Environment-specific configurations
  - Memory-safe `collectstatic` / docs build (one-off containers; optional
    `DEPLOY_NO_CACHE=1` for a full image rebuild without Docker layer cache)

### 🔧 Operations

- [**operations/**](operations/) - Day-to-day operations and maintenance
  - Monitoring and logging
  - Backup and restore procedures
  - Troubleshooting technical issues
  - Database maintenance
  - Performance tuning

### 📢 Features (implementadas)

- [**REPORT_WORKFLOW_AND_SIGNATURE.md**](REPORT_WORKFLOW_AND_SIGNATURE.md) - Bloque de informe en protocolo/procesamiento, permiso `can_create_reports` y firma digital obligatoria para PDF
- [**PROTOCOL_BILLING.md**](PROTOCOL_BILLING.md) - Sección «Facturar a» (`ProtocolBilling`): defaults del vet, detalle/impresión e informe HTML+PDF (Steps 03/06; OT Step 07 pendiente)
- [**FULL_ADMIN_MULTI_PROFILE.md**](FULL_ADMIN_MULTI_PROFILE.md) - Admin completo (Lab+Vet), modos de trabajo y promoción Django Admin (Steps 01/02/03)
- [**LAB_STAFF_VET_PROFILE.md**](LAB_STAFF_VET_PROFILE.md) - Personal de lab con perfil Veterinarian vinculado + modos lab/vet (Steps 01/02/03/16)
- [**DASHBOARD_ANNOUNCEMENT.md**](DASHBOARD_ANNOUNCEMENT.md) - Banner de comunicación en dashboards (admin, Markdown, caché Redis, notificaciones in-app)
- [**VETERINARIAN_APPROVAL_TESTING.md**](VETERINARIAN_APPROVAL_TESTING.md) - Prueba manual del punto 11 (habilitación de veterinarios)
- [**operations/veterinarian-email-verify-and-drafts.md**](operations/veterinarian-email-verify-and-drafts.md) - Verify email POST + borradores sin habilitación (Dic 2026)
- [**operations/protocol-optional-technique-temp-codes.md**](operations/protocol-optional-technique-temp-codes.md) - Técnica/coloración opcionales y temp codes cortos
- [**roadmap/**](roadmap/) - Planificación FCV (puntos 1–12 del roadmap priorizado)
- [**STEP_21_PRODUCTION_DEPLOYMENT.md**](STEP_21_PRODUCTION_DEPLOYMENT.md) - Notificaciones in-app y Sockudo en producción

### 📁 Archive

- [**archive/**](archive/) - Historical documentation and planning materials
  - Development steps
  - Planning documents
  - Meeting notes
  - Old documentation versions

---

## 🎯 Quick Links

### For Developers
- [README.md](README.md) - Start here for project overview
- [setup/](setup/) - Development environment setup
- [IDE_SETUP.md](IDE_SETUP.md) - Configure your IDE

### For DevOps/SysAdmins
- [deployment/](deployment/) - Production deployment
- [operations/](operations/) - System operations and maintenance
- [configuration/](configuration/) - System configuration

### For Project Managers
- [archive/](archive/) - Planning and historical documents
- [REORGANIZATION_SUMMARY.md](REORGANIZATION_SUMMARY.md) - Documentation structure

---

## 📖 User Documentation

For end-user documentation (veterinarians, histopathologists, lab staff, administrators), see:
- [**User Documentation**](../) - User-facing guides and manuals (in Spanish)

---

## 🔍 Documentation Structure

```
docs/
├── index.md                    # User documentation index (Spanish)
├── getting-started/            # User getting started guides
├── user-guides/                # Role-specific user guides
├── workflows/                  # Business process workflows
├── common-tasks/               # Common user tasks
├── troubleshooting/            # User troubleshooting
└── internal/                   # ← You are here (Technical docs)
    ├── index.md               # This file
    ├── README.md              # Project overview
    ├── IDE_SETUP.md           # IDE configuration
    ├── REORGANIZATION_SUMMARY.md
    ├── setup/                 # Setup guides
    ├── configuration/         # Configuration guides
    ├── deployment/            # Deployment guides
    ├── operations/            # Operations guides
    └── archive/               # Historical documents
```

---

## 🤝 Contributing

When adding technical documentation:
1. Place in the appropriate subdirectory
2. Update this index
3. Follow existing markdown conventions
4. Include code examples where relevant
5. Keep documentation up to date with code changes

---

*Last updated: December 2026*
