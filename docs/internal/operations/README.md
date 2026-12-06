# Operations Documentation

Day-to-day operations, maintenance, and troubleshooting.

## 📑 Contents

### [Backup & Restore](./backup-restore.md)
Database backup procedures and restore operations.

**When to use**: Daily backups, disaster recovery, data migration

### [Troubleshooting](./troubleshooting.md)
Common issues and their solutions.

**When to use**: Debugging problems, error resolution

### [Production Checklist](./production-checklist.md)
Pre-launch verification checklist for production deployments.

**When to use**: Before going live, after major updates

### [Monitoring](./monitoring.md)
Sentry configuration and monitoring setup.

**When to use**: Error tracking, performance monitoring, debugging

### [Veterinarian email verify & drafts](./veterinarian-email-verify-and-drafts.md)
Verificación de email (POST confirm), creación atómica de cuentas, y borradores sin habilitación admin.

**When to use**: Onboarding MV, debug de verificación, gate `is_verified`

### [Protocol technique & temp codes](./protocol-optional-technique-temp-codes.md)
Técnica/coloración opcionales y formato corto `TMP-CT-YYMMDD-NNN`.

**When to use**: Formularios de protocolo, etiquetas con código temporal

### Protocol billing («Facturar a»)
Documentación de feature (no solo ops): [PROTOCOL_BILLING.md](../PROTOCOL_BILLING.md) — Steps 03/06; sync OT pendiente.

**When to use**: Modelo `ProtocolBilling`, create/edit, detalle/impresión, informe HTML+PDF

### [Veterinarian profile license NULL](./veterinarian-profile-license-null.md)
Fix de matrícula vacía al completar perfil (IntegrityError en Postgres).

### [Lab staff signature edit](./lab-staff-signature-edit.md)
Edición de firma digital y texto bajo la firma para personal de lab.

## 🎯 Common Operations

### Daily Tasks
- Monitor application logs
- Review system health
- Check backup completion

### Weekly Tasks
- Review and archive old backups
- Check disk space usage
- Review error logs

### Monthly Tasks
- System updates
- Security patches
- Performance review

## ⚡ Quick Operations

### Backup Database
```bash
./run db:dump
# Creates: backups/adlab_dump_YYYYMMDD_HHMMSS.sql
```

### View Logs
```bash
# Application logs
docker compose logs -f web

# All services
docker compose logs -f

# Specific service
docker compose logs -f postgres
```

### Restart Services
```bash
# Restart all
docker compose restart

# Restart specific service
docker compose restart web
```

### Check System Health
```bash
# Service status
docker compose ps

# Resource usage
docker stats

# Database connection
./run psql -c "SELECT version();"
```

## 🚨 Emergency Procedures

### Application Down
1. Check logs: `docker compose logs -f web`
2. Check service status: `docker compose ps`
3. Restart if needed: `docker compose restart web`
4. Review [Troubleshooting](./troubleshooting.md)

### Database Issues
1. Check PostgreSQL logs: `docker compose logs -f postgres`
2. Test connection: `./run psql -c "SELECT 1;"`
3. If needed, restore from backup: [Backup & Restore](./backup-restore.md)

### Disk Space Full
1. Check usage: `df -h`
2. Clean up: `docker system prune -a`
3. Archive old backups
4. Review log file sizes

## 📊 Monitoring

### Sentry (Active)
- **Error Tracking**: All errors sent to Sentry automatically
- **Performance**: Request traces and profiling data
- **Environment**: Development/production separation
- **Access**: Sentry dashboard for detailed analysis

See [Monitoring](./monitoring.md) for detailed configuration.

### Log Files
- Application: `docker compose logs web`
- PostgreSQL: `docker compose logs postgres`
- Nginx: `/var/log/nginx/`
- Celery: `docker compose logs worker`

## 🔗 Related Documentation

- [Deployment](../deployment/) - Deployment procedures
- [Configuration](../configuration/) - System configuration
- [Setup](../setup/) - Development setup

---

[← Back to Documentation Home](../README.md)
