# Arquitectura Plugin del despliegue Odoo 19

Este documento explica cómo el despliegue del Parcial 3 (Odoo 19 + PostgreSQL 16 en Docker Compose)
aplica la **arquitectura plugin** para incorporar la Facturación Electrónica SUNAT, sin modificar ni una
línea del núcleo de Odoo.

**Contenido**

1. [El patrón: arquitectura plugin (microkernel)](#1-el-patrón-arquitectura-plugin-microkernel)
2. [Cómo lo implementa Odoo](#2-cómo-lo-implementa-odoo)
3. [Vista de despliegue: los plugins en Docker](#3-vista-de-despliegue-los-plugins-en-docker)
4. [Los plugins de este despliegue](#4-los-plugins-de-este-despliegue)
5. [El contrato del plugin: `__manifest__.py`](#5-el-contrato-del-plugin-__manifest__py)
6. [Puntos de extensión, con código real del addon](#6-puntos-de-extensión-con-código-real-del-addon)
7. [Ciclo de vida de un plugin](#7-ciclo-de-vida-de-un-plugin)
8. [Los plugins en ejecución: una venta en el POS](#8-los-plugins-en-ejecución-una-venta-en-el-pos)
9. [Decisiones de diseño](#9-decisiones-de-diseño)
10. [Ventajas y costos observados](#10-ventajas-y-costos-observados)
11. [Cómo agregar otro plugin](#11-cómo-agregar-otro-plugin)

---

## 1. El patrón: arquitectura plugin (microkernel)

La arquitectura plugin (también llamada *microkernel*) separa un sistema en dos tipos de componentes:

| Componente | Responsabilidad |
|---|---|
| **Núcleo** (*core system*) | Lo mínimo para que el sistema funcione y la infraestructura común que usan todos. |
| **Plugins** (*plug-in modules*) | Componentes independientes que agregan o cambian funcionalidad. Se pueden agregar o quitar sin modificar el núcleo. |
| **Registro** (*registry*) | Sabe qué plugins existen, cuáles están activos y cómo encontrarlos. |
| **Contrato** | Lo que un plugin debe declarar para que el núcleo lo acepte (nombre, versión, dependencias, recursos). |
| **Puntos de extensión** | Los lugares concretos donde un plugin puede enchufarse para extender el núcleo o a otros plugins. |

El objetivo es la **extensibilidad**: el sistema crece agregando plugins, no editando el núcleo.

## 2. Cómo lo implementa Odoo

Odoo es uno de los ejemplos más completos de este patrón: **casi todo es un plugin**. Hasta Contabilidad
(`account`), Ventas (`sale`) y el Punto de Venta (`point_of_sale`) son módulos que se instalan sobre un
núcleo pequeño.

| Elemento del patrón | En Odoo | En este proyecto |
|---|---|---|
| Núcleo | Servidor Odoo: ORM, servidor HTTP, cargador de módulos, módulo `base`, framework web/OWL | Imagen `odoo:19.0` (no se modifica) |
| Plugin | **Módulo** (*addon*): carpeta con `__manifest__.py` | `pe_edi_sunat`, `l10n_pe_accounting_pro`, `pe_pos_edi_sunat`, `pe_edi_sunat_stock` |
| Descubrimiento de plugins | `addons_path`: lista de carpetas donde buscar módulos | `config/odoo.conf` → `/mnt/extra-addons`, `/mnt/plugins/l10n_pe_accounting_pro` |
| Registro | Tabla `ir_module_module` (estado de cada módulo) + `Registry` del ORM (modelos activos por base de datos) | Base `odoo_docker` |
| Contrato | `__manifest__.py`: `version`, `depends`, `data`, `assets`, `auto_install`, `external_dependencies`… | Ver [sección 5](#5-el-contrato-del-plugin-__manifest__py) |
| Puntos de extensión | Herencia de modelos (`_inherit`), sobrescritura con `super()`, herencia de vistas (XPath), de reportes QWeb, `patch()` en JavaScript, plantillas OWL, grupos y permisos, menús | Ver [sección 6](#6-puntos-de-extensión-con-código-real-del-addon) |

```mermaid
flowchart TB
    subgraph CORE["Núcleo: servidor Odoo 19 (imagen odoo:19.0)"]
        direction LR
        LOADER["Cargador de módulos<br/>lee __manifest__.py<br/>resuelve depends"]
        ORM["ORM + Registry<br/>compone los modelos"]
        WEB["Framework web<br/>OWL · assets"]
    end
    subgraph STD["Plugins estándar de Odoo"]
        direction LR
        ACC["account"] --- LAT["l10n_latam_invoice_document"] --- PE["l10n_pe"] --- POSM["point_of_sale"] --- STK["stock"]
    end
    subgraph TP["Plugins de terceros: ./plugins/l10n_pe_accounting_pro (solo lectura)"]
        direction LR
        EDI["pe_edi_sunat<br/>Facturación Electrónica"]
        PRO["l10n_pe_accounting_pro<br/>Contabilidad Perú"]
        PPOS["pe_pos_edi_sunat<br/>FE desde el POS"]
    end
    subgraph OWN["Plugins propios: ./addons"]
        BR["pe_edi_sunat_stock<br/>puente GRE ↔ Inventario"]
    end
    CORE --> STD
    STD --> TP
    TP --> OWN
```

## 3. Vista de despliegue: los plugins en Docker

Docker no cambia el patrón: decide **cómo llegan los plugins al núcleo**. La imagen oficial `odoo:19.0`
es el núcleo inmutable; los plugins entran por *bind mounts* y `odoo.conf` le dice al cargador dónde buscarlos.

```mermaid
flowchart LR
    NAV["Navegador"] -->|"http://localhost:8010"| ODOO
    subgraph COMPOSE["docker compose · red oddo-docker_default"]
        ODOO["odoo · odoo:19.0<br/>:8069 · healthcheck /web/health"]
        DB[("db · postgres:16<br/>healthcheck pg_isready")]
        ODOO -->|"db:5432"| DB
    end
    CONF["./config/odoo.conf<br/>addons_path"] -.->|"/etc/odoo"| ODOO
    ADD["./addons<br/>plugins propios"] -.->|"/mnt/extra-addons"| ODOO
    PLG["./plugins<br/>plugins de terceros"] -.->|"/mnt/plugins (ro)"| ODOO
    VW[("volumen odoo-web-data<br/>filestore: XML, CDR, .pfx")] -.->|"/var/lib/odoo"| ODOO
    VD[("volumen odoo-db-data")] -.-> DB
    ODOO ==>|"HTTPS · SOAP billService"| SUNAT["SUNAT<br/>Beta / Producción"]
```

`config/odoo.conf`:

```ini
addons_path = /mnt/extra-addons,/mnt/plugins/l10n_pe_accounting_pro
```

Al arrancar, Odoo registra las rutas (se ve en el log):

```text
odoo: addons paths: ['/usr/lib/python3/dist-packages/odoo/addons', ..., '/mnt/extra-addons',
                     '/mnt/plugins/l10n_pe_accounting_pro', ...]
```

Cada subcarpeta con `__manifest__.py` dentro de esas rutas es un plugin candidato. Los módulos estándar
de Odoo se cargan siempre, aunque no estén en la lista.

## 4. Los plugins de este despliegue

| Plugin | Origen | Depende de | Qué agrega | Instalación |
|---|---|---|---|---|
| `pe_edi_sunat` | Tercero (docente), portado a 19 | `l10n_pe`, `l10n_latam_invoice_document`, `account_debit_note` | Certificado digital, XML UBL 2.1 firmado, envío SOAP a SUNAT, CDR, QR, RIDE, Guía de Remisión | Manual |
| `l10n_pe_accounting_pro` | Tercero (docente), portado a 19 | `pe_edi_sunat`, `l10n_pe` | PLE, detracciones, retenciones/percepciones, activos fijos, cierre, estados financieros, PLAME | Manual |
| `pe_pos_edi_sunat` | Tercero (docente), portado a 19 | `pe_edi_sunat`, `point_of_sale` | Boleta/Factura automática al cobrar en el POS, QR en el ticket | Manual |
| `pe_edi_sunat_stock` | **Propio** (este proyecto) | `pe_edi_sunat`, `stock` | Vincula la Guía de Remisión con el albarán de Inventario | **Automática** (`auto_install`) |
| `l10n_pe_pos` | Estándar de Odoo | `l10n_pe`, `point_of_sale` | Cliente "Consumidor Final" y datos peruanos en el POS | **Automática** (`auto_install`) |

Grafo de dependencias (una flecha `A → B` significa "A depende de B"):

```mermaid
flowchart BT
    account["account"]
    latam["l10n_latam_invoice_document"] --> account
    debit["account_debit_note"] --> account
    l10npe["l10n_pe"] --> account
    stock["stock"]
    pos["point_of_sale"] --> account
    pos --> stock
    edi["pe_edi_sunat"] --> l10npe
    edi --> latam
    edi --> debit
    pro["l10n_pe_accounting_pro"] --> edi
    ppos["pe_pos_edi_sunat"] --> edi
    ppos --> pos
    bridge["pe_edi_sunat_stock<br/>(auto_install)"] -.-> edi
    bridge -.-> stock
    pepos["l10n_pe_pos<br/>(auto_install)"] -.-> l10npe
    pepos -.-> pos

    classDef tercero fill:#e8f0fe,stroke:#1a73e8,color:#0b3d91
    classDef propio fill:#e6f4ea,stroke:#188038,color:#0d4a1f
    class edi,pro,ppos tercero
    class bridge propio
```

El cargador usa este grafo para decidir el **orden de carga** (orden topológico): un plugin siempre se carga
después de todo aquello de lo que depende. Por eso `l10n_pe_accounting_pro` puede extender lo que agregó
`pe_edi_sunat`, y `pe_edi_sunat` puede extender lo que agregó `account`.

## 5. El contrato del plugin: `__manifest__.py`

Extracto de [`pe_edi_sunat/__manifest__.py`](../plugins/l10n_pe_accounting_pro/pe_edi_sunat/__manifest__.py):

```python
{
    'name': "Perú - Facturación Electrónica SUNAT (Conexión Directa)",
    'version': '19.0.1.0.0',                 # serie del núcleo + versión propia
    'depends': ['l10n_pe', 'l10n_latam_invoice_document', 'account_debit_note', 'account', 'mail'],
    'external_dependencies': {'python': ['cryptography', 'lxml', 'qrcode']},
    'data': [                                # se cargan en este orden al instalar/actualizar
        'security/pe_edi_groups.xml',
        'security/ir.model.access.csv',
        'views/pe_edi_certificate_views.xml',
        # ...
        'report/pe_edi_invoice_report.xml',
    ],
    'installable': True,
    'application': True,
}
```

| Clave | Qué le promete el plugin al núcleo |
|---|---|
| `version` | Para qué **serie** del núcleo fue escrito (`19.0.`) y su versión propia (`1.0.0`). |
| `depends` | Qué otros plugins necesita. El núcleo los instala antes y respeta ese orden de carga. |
| `external_dependencies` | Librerías del sistema que deben existir; si falta una, la instalación se bloquea con un mensaje claro. |
| `data` | Archivos XML/CSV (vistas, menús, permisos, datos) que se cargan en ese orden. |
| `assets` | Archivos JS/XML/CSS que se inyectan en un *bundle* del frontend (por ejemplo `point_of_sale._assets_pos`). |
| `auto_install` | Si es `True`, el núcleo lo instala solo cuando **todas** sus dependencias están instaladas. |

**El contrato de versión, en la práctica.** El addon original declaraba `'version': '18.0.1.0.0'`. Al copiarlo
al despliegue de Odoo 19, el núcleo lo rechazó antes de cargar una sola línea de Python:

```text
WARNING odoo.modules.module: The module pe_edi_sunat has an incompatible version, setting installable=False
```

Es el contrato cumpliendo su función: un plugin escrito para la API de Odoo 18 no puede asumir que funciona
sobre la de Odoo 19. Portarlo fue verificar cada punto de extensión contra la API nueva
(detalle en [`PORT_ODOO19.md`](../plugins/l10n_pe_accounting_pro/PORT_ODOO19.md)).

## 6. Puntos de extensión, con código real del addon

### 6.1 Herencia de modelos: agregar datos a un modelo del núcleo

Sin tocar la tabla ni el código de `account`, `pe_edi_sunat` agrega a las facturas el estado SUNAT,
el XML firmado, la CDR y el QR:

```python
# plugins/l10n_pe_accounting_pro/pe_edi_sunat/models/account_move.py
class AccountMove(models.Model):
    _inherit = 'account.move'          # "extiendo el modelo account.move", no creo uno nuevo

    l10n_pe_edi_state = fields.Selection([
        ('to_send', 'Por enviar'), ('sent', 'Enviado'),
        ('accepted', 'Aceptado por SUNAT'), ('rejected', 'Rechazado por SUNAT'), ('error', 'Error'),
    ], string="Estado SUNAT", copy=False, tracking=True)
    l10n_pe_edi_xml_file = fields.Binary(string="XML firmado", copy=False, attachment=True)
    l10n_pe_edi_cdr_code = fields.Char(string="Código CDR", copy=False)
```

Al instalar, el ORM agrega las columnas a la tabla `account_move` de PostgreSQL.

### 6.2 Sobrescritura de comportamiento con `super()`: la cadena de plugins

Odoo **compone la clase final de cada modelo en tiempo de ejecución**, apilando las clases de todos los plugins
instalados que la heredan, en el orden del grafo de dependencias. Cada plugin llama a `super()` para ceder el
control al anterior:

```mermaid
flowchart LR
    A["account<br/>_get_starting_sequence()<br/>→ 'INV/2026/00000'"] --> B["l10n_latam_invoice_document<br/>→ 'F 00000000'"] --> C["pe_edi_sunat<br/>→ 'F001-00000000'"]
    C --> D["Clase final account.move<br/>(la que usa Odoo)"]
```

```python
# pe_edi_sunat/models/account_move.py
def _get_starting_sequence(self):
    # Hace que la numeración de Odoo produzca directamente la forma SUNAT "SERIE-CORRELATIVO"
    if (self.journal_id.l10n_latam_use_documents and self.l10n_latam_document_type_id
            and self.company_id.account_fiscal_country_id.code == 'PE'
            and self.journal_id.l10n_pe_edi_series):
        return "%s-00000000" % self.journal_id.l10n_pe_edi_series
    return super()._get_starting_sequence()    # si no aplica, delega al plugin anterior
```

Resultado: la primera factura del diario con serie `F001` se llama `F001-00000001`, que es exactamente lo que
exige SUNAT.

Otro ejemplo, entre plugins de terceros: `l10n_pe_accounting_pro` extiende la publicación de comprobantes para
registrar cada venta en el PLE:

```python
# l10n_pe_accounting_pro/models/account_move.py
def _post(self, soft=True):
    posted = super()._post(soft=soft)          # primero publica (account + los demás plugins)
    for move in posted.sudo():
        move._l10n_pe_accounting_create_detraction_if_needed()
        move._l10n_pe_accounting_create_ple_line()
    return posted
```

### 6.3 Herencia de vistas: modificar pantallas con XPath

El plugin no copia el formulario de factura: declara **dónde** insertar sus elementos.

```xml
<!-- pe_edi_sunat/views/account_move_views.xml -->
<record id="view_move_form" model="ir.ui.view">
    <field name="model">account.move</field>
    <field name="inherit_id" ref="account.view_move_form"/>   <!-- vista del núcleo que extiendo -->
    <field name="arch" type="xml">
        <xpath expr="//header" position="inside">
            <button name="action_l10n_pe_edi_generate_and_send" type="object"
                    string="Generar y enviar a SUNAT" class="oe_highlight"
                    groups="pe_edi_sunat.group_pe_edi_user"
                    invisible="not l10n_pe_edi_is_required or state != 'posted' or l10n_pe_edi_state in ('accepted',)"/>
        </xpath>
        <xpath expr="//notebook" position="inside">
            <page string="SUNAT" name="pe_edi_sunat" invisible="not l10n_pe_edi_is_required">...</page>
        </xpath>
    </field>
</record>
```

En el formulario final conviven la pestaña **SUNAT** (de `pe_edi_sunat`) y **Perú - Contabilidad Pro**
(de `l10n_pe_accounting_pro`), cada una aportada por un plugin distinto:

![Factura aceptada por SUNAT](img/factura-aceptada-sunat.png)

### 6.4 Herencia de reportes QWeb: la representación impresa

```xml
<!-- pe_edi_sunat/report/pe_edi_invoice_report.xml -->
<template id="report_invoice_document" inherit_id="account.report_invoice_document">
    <xpath expr="//div[@id='informations']" position="after">
        <div class="row mb-4" t-if="o.l10n_pe_edi_is_required">
            <img t-att-src="image_data_uri(o.l10n_pe_edi_qr_image)"/> ...
            Representación impresa de la FACTURA ELECTRÓNICA ... Hash: <span t-field="o.l10n_pe_edi_hash"/>
        </div>
    </xpath>
</template>
```

### 6.5 Extensión del frontend: `patch()` y plantillas OWL

El POS corre en el navegador. Para extenderlo el plugin declara archivos en un *bundle* de assets:

```python
# pe_pos_edi_sunat/__manifest__.py
'assets': {
    'point_of_sale._assets_pos': [
        'pe_pos_edi_sunat/static/src/js/**/*',
        'pe_pos_edi_sunat/static/src/xml/**/*',
    ],
},
```

…parcha una clase JavaScript del núcleo del POS:

```javascript
// pe_pos_edi_sunat/static/src/js/pos_order_patch.js
import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { qrCodeSrc } from "@point_of_sale/utils";

patch(PosOrder.prototype, {
    l10nPeEdiQrSrc() {
        return this.l10n_pe_edi_qr_data ? qrCodeSrc(this.l10n_pe_edi_qr_data) : "";
    },
});
```

…y extiende la plantilla OWL del ticket en el punto que Odoo deja preparado para eso (`before-footer`):

```xml
<!-- pe_pos_edi_sunat/static/src/xml/order_receipt_patch.xml -->
<t t-name="pe_pos_edi_sunat.OrderReceipt" t-inherit="point_of_sale.OrderReceipt" t-inherit-mode="extension">
    <xpath expr="//div[hasclass('before-footer')]" position="after">
        <div t-if="order.l10n_pe_edi_document_number">
            Comprobante SUNAT: <t t-esc="order.l10n_pe_edi_document_number"/>
            <img t-att-src="order.l10nPeEdiQrSrc()" class="pos-receipt-qrcode"/>
        </div>
    </xpath>
</t>
```

<img src="img/ticket-pos-sunat.png" alt="Ticket del POS con el comprobante SUNAT y su QR" width="300">

### 6.6 Seguridad: grupos, privilegios y permisos

Cada plugin trae sus propios grupos y reglas de acceso (`security/*.xml`, `ir.model.access.csv`) y los
**engancha** a los del núcleo con `implied_ids`:

```xml
<!-- pe_edi_sunat/security/pe_edi_groups.xml -->
<record id="group_pe_edi_user" model="res.groups">
    <field name="name">Usuario de Facturación Electrónica</field>
    <field name="privilege_id" ref="res_groups_privilege_pe_edi"/>
    <field name="implied_ids" eval="[(4, ref('account.group_account_invoice'))]"/>
</record>
```

Los campos sensibles también se protegen a nivel de campo (`groups=` en Python): la Clave SOL solo la puede
leer el Administrador de FE, pero el servidor la usa con `sudo()` al firmar, así que un cajero puede emitir
comprobantes sin poder verla.

### 6.7 Módulos puente (`auto_install`): integraciones opcionales entre plugins

Un **módulo puente** une dos plugins que no se conocen entre sí, y se activa solo cuando ambos están
instalados. Odoo usa este patrón en su propio código (`sale_stock`, `purchase_stock`, `l10n_pe_pos`…).

El addon original tenía un campo `picking_id` hacia `stock.picking` (Inventario) dentro de `pe_edi_sunat`, sin
declarar `stock` como dependencia. En una base sin Inventario, el núcleo no podía cargar el plugin:

```text
AssertionError: Field pe.edi.despatch.picking_id with unknown comodel_name 'stock.picking'
```

La solución fue mover esa integración a un plugin propio, [`addons/pe_edi_sunat_stock`](../addons/pe_edi_sunat_stock):

```python
# addons/pe_edi_sunat_stock/__manifest__.py
'depends': ['pe_edi_sunat', 'stock'],
'auto_install': True,      # se instala solo cuando existen pe_edi_sunat Y stock
```

```python
# addons/pe_edi_sunat_stock/models/pe_edi_despatch.py
class PeEdiDespatch(models.Model):
    _inherit = 'pe.edi.despatch'
    picking_id = fields.Many2one('stock.picking', string="Albarán de origen", ...)

    @api.onchange('picking_id')
    def _onchange_picking_id(self):
        ...  # precarga destinatario, mercadería y peso bruto desde el albarán
```

Así `pe_edi_sunat` queda liviano (no obliga a instalar Inventario), y la integración aparece sola el día que
se instala Inventario. En la prueba, al instalar el POS (que trae `stock`), Odoo instaló automáticamente
`pe_edi_sunat_stock` y `l10n_pe_pos`, sin que nadie los pidiera.

## 7. Ciclo de vida de un plugin

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Descubierto: carpeta con __manifest__.py en addons_path
    Descubierto --> NoInstalable: version de otra serie<br/>(18.0 sobre Odoo 19)
    Descubierto --> Disponible: contrato válido
    Disponible --> Instalado: -i nombre · botón Instalar · auto_install
    Instalado --> Instalado: -u nombre (actualizar)
    Instalado --> Disponible: Desinstalar
    NoInstalable --> Descubierto: se corrige el manifiesto (port)
```

Lo que hace el núcleo al **instalar** un plugin:

1. Lee el `__manifest__.py` y verifica `version`, `depends` y `external_dependencies`.
2. Instala primero las dependencias que falten, en orden topológico.
3. Importa el paquete Python del plugin: sus clases de modelo se registran en el `Registry`.
4. Recompone los modelos afectados (la cadena de `_inherit` de la [sección 6.2](#62-sobrescritura-de-comportamiento-con-super-la-cadena-de-plugins)) y crea o altera las tablas.
5. Carga los archivos de `data` en orden (grupos, permisos, vistas, menús, reportes) y valida cada vista heredada.
6. Marca el plugin como `installed` en `ir_module_module` y revisa si algún plugin `auto_install` ya tiene todas sus dependencias.

Comandos en este despliegue:

| Acción | Comando |
|---|---|
| Instalar | `docker compose run --rm odoo odoo -d odoo_docker -i pe_edi_sunat --stop-after-init` |
| Actualizar tras cambiar el código | `docker compose run --rm odoo odoo -d odoo_docker -u pe_edi_sunat --stop-after-init` |
| Ver el estado en el registro | `docker compose exec db psql -U odoo -d odoo_docker -c "select name, state, latest_version from ir_module_module where name like 'pe\_%'"` |

## 8. Los plugins en ejecución: una venta en el POS

Una sola acción del cajero atraviesa cinco plugins. Ninguno conoce el código interno de los demás: cada uno
se engancha en un punto de extensión y llama a `super()`.

```mermaid
sequenceDiagram
    autonumber
    actor C as Cajero
    participant UI as POS en el navegador<br/>(point_of_sale + parche JS)
    participant PO as pos.order<br/>(point_of_sale + pe_pos_edi_sunat)
    participant AM as account.move<br/>(account + pe_edi_sunat + l10n_pe_accounting_pro)
    participant T as Herramientas de pe_edi_sunat<br/>UBL · firma · SOAP
    participant S as SUNAT billService
    C->>UI: Cobrar
    UI->>PO: sync_from_ui(orden)
    PO->>PO: _process_saved_order() [extensión: toda venta lleva comprobante]
    PO->>AM: _prepare_invoice_vals() [extensión: diario Boleta B001 o Factura F001]
    AM->>AM: _post() [extensión de l10n_pe_accounting_pro: línea del PLE]
    PO->>AM: action_l10n_pe_edi_generate_and_send() con sudo()
    AM->>T: XML UBL 2.1 + firma XMLDSig RSA-SHA256
    T->>S: sendBill (ZIP con el XML firmado, WS-Security)
    S-->>T: CDR "ha sido aceptada"
    T-->>AM: estado Aceptado, CDR, hash y QR
    PO-->>UI: read_pos_data(): número SUNAT, estado y QR
    UI-->>C: Ticket con "Comprobante SUNAT" y QR
```

## 9. Decisiones de diseño

| # | Decisión | Alternativa descartada | Por qué |
|---|---|---|---|
| D1 | Plugins de terceros en `./plugins/<paquete>` y plugins propios en `./addons`, cada uno como una entrada de `addons_path` | Mezclar todo en `./addons` | Deja claro de quién es cada código. Un paquete de terceros se actualiza reemplazando su carpeta, sin tocar los módulos propios (es como se organizan los repositorios de la OCA). |
| D2 | `./plugins` montado en **solo lectura** (`:ro`) | Montaje de lectura y escritura | El código de terceros es inmutable en ejecución: el contenedor no puede modificarlo. |
| D3 | Copia portada dentro del repositorio, con el diff documentado en [`docs/port-odoo19.patch`](port-odoo19.patch) | Submódulo de git apuntando al repositorio original | El original solo existe para Odoo 18 y no carga en 19. Cuando el autor publique la rama 19.0, basta reemplazar la carpeta. |
| D4 | Módulo puente `pe_edi_sunat_stock` con `auto_install` | Agregar `stock` a `depends` de `pe_edi_sunat` | No obliga a instalar Inventario para facturar. Es el mismo patrón que usa Odoo. |
| D5 | Healthchecks en ambos servicios y `depends_on: condition: service_healthy` | `depends_on` simple | Odoo arranca solo cuando PostgreSQL acepta conexiones, y `docker compose ps` muestra si Odoo responde. |

## 10. Ventajas y costos observados

Lo que se observó en este trabajo, no solo lo que dice la teoría:

**Ventajas**

- **Extensión sin tocar el núcleo.** Se agregó facturación electrónica, contabilidad peruana y POS fiscal sin
  modificar una línea de Odoo. La imagen `odoo:19.0` sigue siendo la oficial.
- **Plugins que extienden plugins.** `l10n_pe_accounting_pro` y `pe_pos_edi_sunat` se apoyan en `pe_edi_sunat`, que
  se apoya en `l10n_pe`, que se apoya en `account`.
- **Integraciones opcionales.** Con `auto_install`, la integración con Inventario o con el POS aparece sola cuando
  tiene sentido.
- **Despliegue independiente.** Instalar, actualizar o quitar un plugin es un comando; el resto del sistema no se
  vuelve a desplegar.

**Costos y riesgos**

- **El contrato de versión obliga a portar.** Un plugin de Odoo 18 no carga en 19. Hubo que adaptar 6 puntos
  (grupos, restricciones SQL, acciones, menús, ticket del POS).
- **Los plugins dependen de APIs internas del núcleo.** El addon extiende métodos internos como
  `_get_starting_sequence()`, `_post()` o `_generate_pos_order_invoice()`, no una API pública estable. Cuando
  Odoo 19 eliminó `export_for_printing()` del POS, el parche original habría dejado de ejecutarse **sin dar error**.
- **Una dependencia no declarada rompe el aislamiento.** El campo hacia `stock.picking` funcionaba en la máquina
  del autor solo porque tenía Inventario instalado.
- **Elegir el punto de extensión equivocado deja huecos.** Engancharse en `action_post()` en lugar de `_post()` hacía
  que las ventas del POS no llegaran al Registro de Ventas.
- **Reutilizar un dato de otro plugin sin conocer su significado.** El ticket del POS usaba
  `l10n_latam_document_number` como "número SUNAT", pero `l10n_latam` llena ese campo en **cualquier** factura. Una venta
  en el POS de otra empresa imprimía "Comprobante SUNAT: INV/2026/00010", un comprobante que no existe.
- **Un plugin de terceros es tan confiable como los casos que su autor probó.** El original solo funcionaba con
  IGV 18%. Una venta con productos sin impuesto (inafectos) o con los impuestos "0% Exo" o "0% Ina" de `l10n_pe`
  era rechazada por SUNAT. Además, el botón "Generar y enviar" reenviaba el XML rechazado en vez de corregirlo.
- **Un plugin puede romper a los usuarios de otro.** Al exigir el grupo "Contador" en un registro que se crea al
  publicar, `l10n_pe_accounting_pro` impedía publicar facturas a los usuarios con el grupo estándar "Facturación".
- **Los plugins corren con todos los privilegios del núcleo.** El uso de `sudo()` y de `groups=` tiene que ser
  deliberado. Los secretos (Clave SOL, contraseña del certificado) eran legibles por cualquier usuario interno.

Todos estos puntos se corrigieron y quedaron cubiertos por la prueba automatizada
([`tests/prueba_e2e_sunat.py`](../tests/prueba_e2e_sunat.py)). El detalle está en
[`PORT_ODOO19.md`](../plugins/l10n_pe_accounting_pro/PORT_ODOO19.md).

## 11. Cómo agregar otro plugin

1. **Propio:** créalo en `./addons/<modulo>/` con su `__manifest__.py` (`'version': '19.0.1.0.0'`).
   **De terceros:** copia el repositorio en `./plugins/<paquete>/` y agrega `/mnt/plugins/<paquete>` a `addons_path`
   en `config/odoo.conf`.
2. Verifica que la serie de `version` sea `19.0` y que `depends` declare todo lo que el código usa.
3. Reinicia Odoo para que vuelva a leer `addons_path`: `docker compose restart odoo`.
4. Instálalo desde **Aplicaciones → Actualizar lista de aplicaciones**, o con
   `docker compose run --rm odoo odoo -d odoo_docker -i <modulo> --stop-after-init`.
5. Revisa el log: `docker compose logs odoo | grep -E "WARNING|ERROR"`.
