# Cómo crear órdenes de trabajo

Esta guía te explica cómo crear y gestionar órdenes de trabajo para facturación y pago de servicios del laboratorio.

**IMPORTANTE: Esta documentación está completamente en español para servir al personal del laboratorio y veterinarios de habla hispana.**

## 🎯 ¿Qué es una orden de trabajo?

Una orden de trabajo (work order) es un documento que:
- **Agrupa uno o más protocolos**: Para facturación conjunta
- **Detalla los servicios prestados**: Tipos de análisis realizados
- **Muestra los costos**: Precios por cada servicio
- **Incluye información de pago**: Anticipos, saldo, estado de pago
- **Sirve como comprobante**: Para registros contables

> **Nota:** Al crear o editar un protocolo podés definir **Facturar a** (nombre, CUIL/CUIT, domicilio, email, teléfono). Esos datos quedan en el protocolo y se ven en la impresión y en el informe. La orden de trabajo todavía usa sus propios campos de facturación; en una próxima mejora se podrán prellenar desde **Facturar a** del protocolo.

## 📋 Cuándo crear una orden de trabajo

### Momentos apropiados
- **Después de recibir informes**: Cuando los análisis están completos
- **Agrupación de servicios**: Varios protocolos del mismo cliente
- **Solicitud de factura**: Cuando necesitas un comprobante
- **Cierre de mes**: Para facturación periódica

### Ventajas de agrupar protocolos
- **Un solo pago**: Para múltiples servicios
- **Organización**: Todos los servicios juntos
- **Facilita contabilidad**: Un solo documento
- **Descuentos por volumen**: Si aplica

## 🚀 Cómo crear una orden de trabajo

### Paso 1: Acceder a la función
1. **Iniciar sesión** en el sistema
2. **Ir a "Órdenes de Trabajo"** en el menú
3. **Hacer clic en "Nueva Orden de Trabajo"**

_[Espacio para captura de pantalla: Botón de nueva orden de trabajo]_

### Paso 2: Seleccionar protocolos

#### Ver protocolos disponibles
- **Lista de protocolos**: Solo los que tienen informe completo
- **Filtrar por fecha**: Seleccionar rango de fechas
- **Buscar por nombre**: Encontrar protocolos específicos

_[Espacio para captura de pantalla: Lista de protocolos disponibles para orden de trabajo]_

#### Seleccionar protocolos
1. **Marcar checkbox**: Junto a cada protocolo que quieres incluir
2. **Verificar selección**: Asegurarte de que sean los correctos
3. **Hacer clic en "Continuar"**

_[Espacio para captura de pantalla: Protocolos seleccionados]_

### Paso 3: Revisar servicios y precios

#### Detalles automáticos
El sistema calcula automáticamente:
- **Tipo de servicio**: Histopatología o citología
- **Precio por protocolo**: Según el catálogo de precios vigente
- **Subtotal**: Suma de todos los servicios
- **Impuestos**: Si aplican (según configuración)
- **Total**: Monto final a pagar

_[Espacio para captura de pantalla: Desglose de servicios y precios]_

#### Verificar información
- **Revisar cada línea**: Asegurarte de que todo sea correcto
- **Verificar precios**: Que correspondan a lo acordado
- **Confirmar total**: Que el monto sea el esperado

### Paso 4: Información de pago

#### Anticipo (opcional)
- **¿Pagaste un anticipo?**: Ingresar el monto
- **Fecha del anticipo**: Cuándo se realizó el pago
- **Método de pago**: Efectivo, transferencia, tarjeta, etc.

_[Espacio para captura de pantalla: Sección de anticipo]_

#### Saldo pendiente
El sistema calcula automáticamente:
- **Saldo = Total - Anticipo**
- **Muestra el monto a pagar**

### Paso 5: Notas y observaciones

#### Agregar notas (opcional)
- **Condiciones especiales**: Acuerdos de pago
- **Descuentos aplicados**: Si hay descuentos
- **Referencias**: Números de factura, órdenes de compra, etc.

_[Espacio para captura de pantalla: Campo de notas]_

### Paso 6: Generar la orden de trabajo
1. **Revisar toda la información**
2. **Hacer clic en "Generar Orden de Trabajo"**
3. **El sistema crea el documento PDF**
4. **Recibes confirmación**

_[Espacio para captura de pantalla: Confirmación de orden de trabajo generada]_

## 📄 Contenido de la orden de trabajo

### Información en el documento

#### Encabezado
- **Número de orden**: Identificador único (ej: WO-2025-001)
- **Fecha de emisión**: Cuándo se creó
- **Información del laboratorio**: Datos de contacto y facturación
- **Información del veterinario**: Tus datos de facturación

_[Espacio para captura de pantalla: Encabezado de orden de trabajo]_

#### Detalle de servicios
Tabla con:
- **Número de protocolo**: Referencia de cada servicio
- **Descripción**: Tipo de análisis realizado
- **Animal**: Paciente analizado
- **Precio unitario**: Costo por servicio
- **Total por línea**: Precio de ese servicio

_[Espacio para captura de pantalla: Tabla de servicios]_

#### Resumen financiero
- **Subtotal**: Suma de todos los servicios
- **Descuentos**: Si se aplicaron
- **Impuestos**: Según corresponda
- **Total**: Monto total a pagar
- **Anticipo**: Monto ya pagado
- **Saldo pendiente**: Lo que falta por pagar

_[Espacio para captura de pantalla: Resumen financiero]_

#### Pie de página
- **Términos y condiciones**: Condiciones de pago
- **Forma de pago**: Cómo realizar el pago
- **Información bancaria**: Para transferencias
- **Firma**: Del laboratorio

## 💾 Descargar y usar la orden de trabajo

### Descargar el PDF
1. **Hacer clic en "Descargar"**
2. **El PDF se descarga** a tu carpeta de Descargas
3. **Guardar en lugar seguro**

### Usar la orden de trabajo
- **Para pagar**: Presentar en el laboratorio o usar para transferencia
- **Para contabilidad**: Anexar a tus registros contables
- **Para clientes**: Si facturaste el servicio al propietario
- **Para impuestos**: Como comprobante de gastos

## 📊 Ver tus órdenes de trabajo

### Lista de órdenes
1. **Ir a "Mis Órdenes de Trabajo"**
2. **Ver todas las órdenes** que has creado
3. **Filtrar por estado**: Pendientes, pagadas, vencidas

_[Espacio para captura de pantalla: Lista de órdenes de trabajo]_

### Estados de pago
- **Pendiente**: Aún no se ha pagado
- **Parcialmente pagado**: Se pagó un anticipo
- **Pagado**: Completamente pagado
- **Vencido**: Pasó la fecha de pago

### Detalles de una orden
1. **Hacer clic en una orden** de la lista
2. **Ver todos los detalles**: Servicios, pagos, historial
3. **Descargar nuevamente**: Si necesitas otra copia

## 💳 Realizar pagos

### Métodos de pago disponibles

#### Transferencia bancaria
1. **Ver información bancaria** en la orden de trabajo
2. **Realizar la transferencia** desde tu banco
3. **Enviar comprobante** al laboratorio
4. **El laboratorio actualiza** el estado de pago

#### Pago en efectivo
1. **Ir al laboratorio** con la orden de trabajo
2. **Realizar el pago** en caja
3. **Recibir recibo** como comprobante
4. **Estado se actualiza** automáticamente

#### Pago con tarjeta
- **En el laboratorio**: Si tienen terminal
- **Por teléfono**: Si ofrecen esta opción
- **En línea**: Si el sistema lo permite (próximamente)

### Confirmar pago
Después de pagar:
1. **Guardar comprobante**: Ticket o recibo
2. **Verificar en el sistema**: Que el estado se actualizó
3. **Contactar si no se actualiza**: Enviar comprobante al laboratorio

## 📧 Notificaciones

### Emails que recibirás
- **Orden creada**: Confirmación con PDF adjunto
- **Recordatorio de pago**: Si hay saldo pendiente
- **Pago confirmado**: Cuando el laboratorio recibe el pago
- **Orden vencida**: Si pasa la fecha de pago

## 🔍 Revisar historial de pagos

### Ver todos tus pagos
1. **Ir a "Historial de Pagos"**
2. **Ver lista completa** de todas tus transacciones
3. **Filtrar por fecha o estado**
4. **Descargar reportes** para contabilidad

_[Espacio para captura de pantalla: Historial de pagos]_

## ❓ Preguntas frecuentes

### ¿Puedo editar una orden de trabajo después de crearla?
**No**, una vez creada no se puede editar. Si hay un error, contacta al laboratorio para anularla y crear una nueva.

### ¿Puedo agregar más protocolos después?
**No**, los protocolos incluidos no se pueden cambiar. Puedes crear una nueva orden para protocolos adicionales.

### ¿Hay descuentos por volumen?
**Consulta con el laboratorio**. Algunos laboratorios ofrecen descuentos para órdenes grandes o clientes frecuentes.

### ¿Cuánto tiempo tengo para pagar?
**Según el acuerdo** con el laboratorio. Típicamente 15-30 días desde la fecha de emisión.

### ¿Puedo pagar en cuotas?
**Consulta con el laboratorio**. Algunos ofrecen planes de pago para montos grandes.

### ¿La orden de trabajo sirve como factura?
**Depende** de la legislación local. En algunos casos es suficiente, en otros necesitas solicitar una factura fiscal adicional.

## 🆘 Si necesitas ayuda

### Problemas comunes
- **No puedo crear la orden**: Verifica que los protocolos tengan informes completos
- **El precio no es correcto**: Contacta al laboratorio para verificar
- **No puedo descargar el PDF**: Intenta con otro navegador o contacta soporte

### Cómo obtener ayuda
1. **Revisar esta guía**: Para encontrar la respuesta
2. **Contactar soporte**: Para problemas técnicos
3. **Llamar al laboratorio**: Para temas de facturación y pago
4. **Hablar con el administrador**: Para acuerdos especiales

---

*Anterior: [Ver informes](accessing-reports.md)*
*Relacionado: [Preguntas frecuentes](../../troubleshooting/faq.md)*
