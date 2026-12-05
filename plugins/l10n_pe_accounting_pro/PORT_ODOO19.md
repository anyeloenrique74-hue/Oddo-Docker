# Port a Odoo 19 del paquete `l10n_pe_accounting_pro`

| | |
|---|---|
| **Origen** | <https://github.com/luissalvador1987/l10n_pe_accounting_pro>, rama `18.0`, commit `d9318da` (2026-09-04) |
| **Destino** | Odoo 19.0 Community (`odoo:19.0`, build 19.0-20261112) |
| **Alcance** | 24 archivos, +158 / −75 líneas. Diff completo: [`docs/port-odoo19.patch`](../../docs/port-odoo19.patch) |
| **Módulos** | `pe_edi_sunat` 19.0.1.0.0 · `l10n_pe_accounting_pro` 19.0.2.0.0 · `pe_pos_edi_sunat` 19.0.1.0.0 |

El código original está escrito para Odoo 18. En Odoo 19 los tres módulos **ni siquiera aparecen**
en Aplicaciones: el registro de módulos los descarta al leer el manifiesto.

```
WARNING odoo.modules.module: The module pe_edi_sunat has an incompatible version, setting installable=False
```

Los cambios se hicieron con el criterio de **tocar lo mínimo**: no se reescribió lógica de negocio
(firma, XML UBL, SOAP, PLE, detracciones, etc.). Cada cambio está comentado en el código.

## A. Compatibilidad con Odoo 19

| # | Archivo(s) | Problema en Odoo 19 | Cambio |
|---|---|---|---|
| A1 | `*/__manifest__.py` (3) | La versión `18.0.x.y.z` no corresponde a la serie del servidor y Odoo marca el módulo como no instalable. | `version` → `19.0.x.y.z`. |
| A2 | `pe_edi_sunat/security/pe_edi_groups.xml`, `l10n_pe_accounting_pro/security/l10n_pe_accounting_groups.xml` | `res.groups.category_id` ya no existe: los grupos se agrupan con un **privilegio** (`res.groups.privilege`). `res.groups.users` se renombró a `user_ids`. | Se crea un `res.groups.privilege` por módulo y los grupos usan `privilege_id`; `users` → `user_ids`. |
| A3 | 3 modelos de `l10n_pe_accounting_pro` (cierre, categoría de detracción, periodo PLAME) | `_sql_constraints` ya no está soportado: Odoo 19 lo **ignora** con un warning y la restricción de unicidad desaparece en silencio. | `models.Constraint(...)`. Los nombres en PostgreSQL quedan iguales (`<tabla>_uniq_*`). |
| A4 | `pe_edi_menus.xml`, `l10n_pe_accounting_menus.xml` | `ir.actions.act_window.target = 'inline'` se eliminó. | Se quita `target` (Odoo 19 hace lo mismo en sus propias acciones de Ajustes). |
| A5 | `l10n_pe_accounting_pro/views/account_config_menus.xml` | El menú `account.account_banks_menu` (Configuración > Bancos) ya no existe. | Los menús *Extractos bancarios* y *Cajas registradoras* se cuelgan de `account.account_account_menu`. Las acciones nativas siguen existiendo. |
| A6 | `pe_pos_edi_sunat/static/src/js/pos_order_patch.js`, `.../xml/order_receipt_patch.xml`, `models/pos_order.py` | El ticket (`OrderReceipt`) ya no recibe un diccionario armado con `export_for_printing()`; recibe el registro `PosOrder` (`props.order`). El parche JS sobre `export_for_printing` nunca se ejecutaría. | La plantilla usa `order.l10n_pe_edi_*` directamente. El QR se pinta con `qrCodeSrc()` a partir del nuevo campo relacionado `l10n_pe_edi_qr_data`, igual que la localización oficial `l10n_jo_edi_pos`. |

## B. Errores del original corregidos (también ocurren en Odoo 18)

| # | Archivo(s) | Error | Cómo se detectó | Cambio |
|---|---|---|---|---|
| B1 | `pe_edi_sunat/models/pe_edi_despatch.py` y su vista | `picking_id = Many2one('stock.picking')` sin `stock` en `depends`. En una base sin Inventario el registro de modelos no carga (`unknown comodel_name 'stock.picking'`). | Instalación en base limpia. | El campo se movió al **módulo puente** [`addons/pe_edi_sunat_stock`](../../addons/pe_edi_sunat_stock) (`auto_install`), que además precarga destinatario, líneas y peso desde el albarán. |
| B2 | `pe_edi_sunat/__manifest__.py` | `external_dependencies` declara `OpenSSL`, que no es un nombre de paquete PyPI y **no se importa en ningún archivo**. | Warning al instalar. | Se quita. |
| B3 | `pe_edi_sunat/models/account_move.py`, `pe_edi_despatch.py` | Firmar y enviar exigía que el **usuario** pudiera leer el certificado. Un cajero del POS (o el propio admin recién instalado) no podía emitir. | Prueba del POS con un cajero real. | El servidor usa el certificado y las credenciales con `sudo()`; el usuario no necesita verlos. |
| B4 | `pe_edi_sunat/models/res_company.py`, `res_config_settings.py`, `pe_edi_certificate.py` y la vista de Ajustes | La Clave SOL, el Client Secret GRE y la contraseña del `.pfx` eran **legibles por cualquier usuario interno** vía RPC, aunque el propio módulo indica que solo debe verlos el Administrador de FE. | Revisión de seguridad. | `groups="pe_edi_sunat.group_pe_edi_manager"` en esos campos. |
| B5 | `pe_edi_sunat/security/pe_edi_groups.xml` | Tras instalar, nadie tenía el grupo de FE: el menú *Facturación Electrónica SUNAT* no aparecía ni para el admin. | Prueba como admin. | El admin se agrega al grupo administrador al instalar, igual que ya hacía `l10n_pe_accounting_pro`. |
| B6 | `pe_pos_edi_sunat/models/pos_order.py` | El envío automático corría con los permisos del cajero (Odoo crea la factura del POS con `sudo()`). Si fallaba antes de registrar estado, la orden quedaba **sin estado y sin botón "Reintentar"**. | Prueba del POS con un cajero real. | Envío con `sudo()` (como el core) y, si falla antes, estado `Error` + registro en el log técnico. |
| B7 | `l10n_pe_accounting_pro/models/account_move.py` | El PLE y la detracción se generaban en `action_post()`, pero Odoo publica las facturas del POS con `_post()`: **las ventas del POS no llegaban al Registro de Ventas**. | Consulta a la base tras vender en el POS. | Se generan en `_post()` (que `action_post()` también llama). Las dos funciones ya eran idempotentes. |
| B8 | `l10n_pe_accounting_pro/models/account_move.py` y `views/account_move_views.xml` | Con el módulo instalado, un usuario con el grupo estándar **Facturación** no podía publicar ni abrir facturas (`AccessError` sobre la línea PLE, detracciones, percepciones y retenciones). | Prueba con un usuario facturador. | Registros de control creados con `sudo()`; campos y pestaña restringidos al grupo Contador. |
| B9 | `pe_pos_edi_sunat/models/pos_order.py` | El número que imprime el ticket era un `related` a `l10n_latam_document_number`, que `l10n_latam` rellena con el nombre de **cualquier** factura. Una venta facturada en un POS de otra empresa imprimía "Comprobante SUNAT: INV/2026/00010 (Aún no confirmado por SUNAT)". | Venta real en el POS "Mueblería" de la empresa de demostración de EE. UU. | Campo calculado que solo devuelve el número si la factura es un comprobante SUNAT (`l10n_pe_edi_is_required`). Cubierto por la última verificación de la prueba. |
| B10 | `pe_edi_sunat/tools/ubl_invoice_builder.py` | La tabla del **Catálogo 05** solo era correcta para IGV, IVAP y Gratuito. Con un producto sin impuesto (se declara Inafecto, 9998) o con los impuestos estándar "0% Ina", "0% Exo", Exportación o ISC de `l10n_pe`, SUNAT rechazaba el comprobante: *2377 – El Name o TaxTypeCode debe corresponder al código de tributo*. Además, el resumen de impuestos agrupaba por impuesto y no por tributo, y podía repetir el mismo código. | Venta real en el POS "Caja SUNAT" con productos de demostración sin impuesto: SUNAT Beta la rechazó. | Tabla completa del Catálogo 05 (Name, TaxTypeCode y categoría UN/ECE por código) y resumen agrupado por tributo. Verificado con una boleta gravada + exonerada + inafecta + sin impuesto aceptada por SUNAT Beta. |
| B11 | `pe_edi_sunat/models/account_move.py` | Tras un Error o un Rechazo, **Generar y enviar a SUNAT** reenviaba el XML anterior en vez de armarlo de nuevo: corregir los datos no servía y SUNAT volvía a rechazar lo mismo. | Al reenviar la boleta rechazada del caso B10. | Solo se reutiliza el XML si está pendiente de envío (`to_send`). Para reenviar el mismo XML tras un corte de red sigue existiendo **Reintentar envío a SUNAT**. |

## C. Verificación

Script reproducible: [`tests/prueba_e2e_sunat.py`](../../tests/prueba_e2e_sunat.py) (29 verificaciones, ver el README
principal). Resultado en una base nueva de Odoo 19:

- Los 3 módulos y el puente instalan **sin warnings**.
- Factura `F001` y Boleta `B001`: XML UBL 2.1 firmado (firma verificada de forma independiente), QR, RIDE y PLE.
- **SUNAT Beta respondió CDR 0** ("ha sido aceptada") para Factura y Boleta, emitidas desde Contabilidad y desde el POS,
  incluida una boleta con líneas gravadas, exoneradas, inafectas y sin impuesto, y un reenvío tras un Error.
- El cajero del POS, sin permisos contables, vende y su venta queda declarada; no puede leer la Clave SOL.
- 31 pantallas de los plugins abiertas sin errores; POS probado en Chromium real, sin errores JavaScript.

## Licencia

Se conservan los archivos `LICENSE` y `COPYRIGHT` originales de cada módulo. El paquete es obra de su autor
(Designweblp) y se incluye aquí con fines académicos, porque así lo pide la tarea del curso.
