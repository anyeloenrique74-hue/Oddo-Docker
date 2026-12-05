# Qué se hizo y cómo replicarlo

Guía del **Parcial 3**: agregar, con **arquitectura plugin**, el addon de Facturación Electrónica
[`l10n_pe_accounting_pro`](https://github.com/luissalvador1987/l10n_pe_accounting_pro) al despliegue de Odoo 19 en
Docker. La [parte 1](#parte-1-qué-se-hizo) resume el trabajo realizado. La [parte 2](#parte-2-cómo-replicarlo) explica
cómo reproducirlo paso a paso e indica qué resultado debe verse en cada paso.

Para profundizar:

- [`ARQUITECTURA_PLUGIN.md`](ARQUITECTURA_PLUGIN.md): el porqué de cada decisión de arquitectura.
- [`PORT_ODOO19.md`](../plugins/l10n_pe_accounting_pro/PORT_ODOO19.md): el detalle de cada cambio al código del addon.

## Resumen

| | Antes (commit `52272bc`) | Después |
|---|---|---|
| **Núcleo** | `odoo:19.0` + `postgres:16` | El mismo núcleo, sin modificar |
| **Plugins** | Carpeta `addons/` vacía | Los 3 módulos del docente en `plugins/` (solo lectura), portados a Odoo 19, más 1 módulo puente propio en `addons/` |
| **Arranque** | Odoo arranca sin esperar a PostgreSQL | Odoo espera a que PostgreSQL esté listo; ambos servicios con *healthcheck* |
| **Facturación electrónica** | No | Factura, Boleta y Notas de Crédito y Débito en XML UBL 2.1 firmado y enviado directo a SUNAT. Factura y Boleta, emitidas desde Facturación y desde el Punto de Venta, fueron aceptadas en el ambiente Beta |
| **Pruebas** | No | Prueba de punta a punta con 29 verificaciones contra SUNAT Beta |
| **Documentación** | README básico | README, arquitectura, registro del port, diff completo y esta guía |

```mermaid
flowchart LR
    UP["Repositorio del docente<br/>rama 18.0 · commit d9318da<br/>(escrito para Odoo 18)"] -->|"paso 1: copiar"| PL["plugins/l10n_pe_accounting_pro<br/>(solo lectura)"]
    PATCH["docs/port-odoo19.patch<br/>port A1–A6 + correcciones B1–B11"] -->|"paso 2: aplicar"| PL
    PL -->|"addons_path"| CORE["Odoo 19 · núcleo<br/>docker compose"]
    BR["addons/pe_edi_sunat_stock<br/>módulo puente propio"] -->|"addons_path"| CORE
    CORE -->|"paso 3: instalar"| DB[("Base de datos")]
    DB -->|"paso 4: configurar Beta"| SUNAT["SUNAT Beta<br/>CDR 0: aceptada"]
```

---

## Parte 1. Qué se hizo

### 1. Análisis del addon

El repositorio del docente no es un solo módulo. Es un **paquete con tres módulos de Odoo**:

| Módulo | Qué hace | Depende de |
|---|---|---|
| `pe_edi_sunat` | Facturación Electrónica: certificado digital, XML UBL 2.1, firma, envío a SUNAT, CDR, QR, Guía de Remisión | `l10n_pe`, `l10n_latam_invoice_document`, `account_debit_note` |
| `l10n_pe_accounting_pro` | Contabilidad Perú: PLE (registros de ventas y compras), detracciones, retenciones, percepciones, activos fijos, cierre mensual, PLAME | `pe_edi_sunat` |
| `pe_pos_edi_sunat` | Emite Boleta o Factura desde el Punto de Venta e imprime número y QR en el ticket | `point_of_sale`, `pe_edi_sunat` |

**Diagnóstico.** El código está escrito para **Odoo 18**: rama `18.0`, versiones `18.0.x`. Al copiarlo tal cual a Odoo 19,
los módulos ni siquiera aparecen en Aplicaciones, porque el registro de módulos los descarta:

```
WARNING odoo.modules.module: The module pe_edi_sunat has an incompatible version, setting installable=False
```

Además, el addon usa varias APIs de Odoo 18 que ya no existen en Odoo 19. Su licencia es **OPL-1**, así que se
conservan sus archivos `LICENSE` y `COPYRIGHT`.

### 2. Preparación del despliegue para recibir plugins

En la arquitectura plugin el núcleo no se toca: se le indica dónde están los plugins. Solo cambiaron dos archivos de
configuración.

**`docker-compose.yml`**:

```diff
   odoo:
-    image: odoo:19.0 # cambia por la versión que necesites
+    image: odoo:19.0 # núcleo (core) de la arquitectura plugin
     depends_on:
-      - db
+      db:
+        condition: service_healthy # espera a que PostgreSQL acepte conexiones
     ...
     volumes:
       - odoo-web-data:/var/lib/odoo
       - ./config:/etc/odoo
       - ./addons:/mnt/extra-addons            # plugins propios del proyecto
+      - ./plugins:/mnt/plugins:ro             # plugins de terceros, solo lectura
     restart: unless-stopped
+    healthcheck:
+      test: ["CMD-SHELL", "curl -fs http://localhost:8069/web/health || exit 1"]
+      interval: 30s
+      timeout: 5s
+      retries: 5
+      start_period: 60s
```

**`config/odoo.conf`**:

```diff
 [options]
-addons_path = /mnt/extra-addons
+addons_path = /mnt/extra-addons,/mnt/plugins/l10n_pe_accounting_pro
 admin_passwd = ...
+http_interface = 0.0.0.0
```

| Cambio | Por qué |
|---|---|
| Carpeta `plugins/` montada en **solo lectura** | Separa el código de terceros (`plugins/`) del propio (`addons/`). El contenedor no puede modificar el addon del docente |
| `addons_path` con las dos carpetas | Es el **registro de carpetas de plugins**: Odoo busca módulos ahí, además de los estándar |
| `depends_on` con `service_healthy` y los dos *healthcheck* | Odoo ya no arranca antes de que PostgreSQL acepte conexiones, y `docker compose ps` muestra si cada servicio está sano |
| `http_interface = 0.0.0.0` | Odoo 19 avisa que en la versión 20 escuchará solo en `127.0.0.1`, lo que rompería el mapeo `8010:8069` |
| `.gitignore` | Evita subir respaldos de la base, certificados (`*.pfx`, `*.key`) y archivos compilados de Python |

### 3. Incorporación del paquete como plugin de terceros

Se copió el contenido del commit `d9318da` (sin la carpeta `.git`) a `plugins/l10n_pe_accounting_pro/`. Todo cambio
posterior quedó registrado en [`docs/port-odoo19.patch`](port-odoo19.patch). Así, cuando el autor publique una
versión para Odoo 19, basta con reemplazar la carpeta y comparar.

### 4. Port a Odoo 19

Seis cambios de compatibilidad, todos mínimos y comentados en el código:

| # | Problema en Odoo 19 | Cambio |
|---|---|---|
| A1 | La versión `18.0.x` marca el módulo como no instalable | `version` → `19.0.x` en los 3 manifiestos |
| A2 | `res.groups.category_id` y `res.groups.users` ya no existen | Grupos con `res.groups.privilege` y `user_ids` |
| A3 | `_sql_constraints` se ignora: la restricción de unicidad desaparecía sin aviso | `models.Constraint(...)` |
| A4 | `target = 'inline'` en acciones de ventana se eliminó | Se quita `target` |
| A5 | El menú *Configuración → Bancos* ya no existe | Los menús del addon se cuelgan de otro menú de configuración contable |
| A6 | El ticket del POS ya no recibe el diccionario de `export_for_printing()` | La plantilla lee el registro `PosOrder` y pinta el QR con `qrCodeSrc()` |

### 5. Pruebas reales y corrección de errores del original

Después del port, el addon se probó como se usaría en una empresa real:

- instalación en una base limpia;
- un cajero sin permisos contables;
- un usuario con el grupo estándar *Facturación*;
- envío real al ambiente Beta de SUNAT.

Así aparecieron **11 errores que también ocurren en Odoo 18**, y se corrigieron:

| # | Error | Corrección |
|---|---|---|
| B1 | En una base sin Inventario el addon no carga (`unknown comodel_name 'stock.picking'`) | El vínculo con Inventario pasó a un **módulo puente** propio: `addons/pe_edi_sunat_stock` (`auto_install`) |
| B2 | Declara una dependencia Python inexistente (`OpenSSL`) | Se quita |
| B3 | Un cajero no podía emitir: firmar exigía que el usuario leyera el certificado | El servidor usa certificado y credenciales con `sudo()` |
| B4 | La Clave SOL y la contraseña del certificado eran legibles por cualquier usuario interno | Campos restringidos al Administrador de FE |
| B5 | Tras instalar, nadie veía el menú de Facturación Electrónica | El admin recibe el grupo al instalar |
| B6 | Si el envío desde el POS fallaba pronto, la orden quedaba sin estado ni botón de reintento | Estado *Error* y registro en el log técnico |
| B7 | Las ventas del POS no llegaban al Registro de Ventas (PLE) | El PLE se genera en `_post()`, que el POS también usa |
| B8 | Un usuario con el grupo *Facturación* no podía publicar ni abrir facturas | Registros de control con `sudo()`; campos restringidos al Contador |
| B9 | Una venta de otra empresa imprimía "Comprobante SUNAT: INV/2026/00010" | Solo se imprime si la factura es un comprobante SUNAT |
| B10 | SUNAT rechazaba (error 2377) las líneas inafectas, exoneradas, sin impuesto o con ISC | Tabla completa del Catálogo 05 y resumen de impuestos agrupado por tributo |
| B11 | Tras un rechazo, "Generar y enviar" reenviaba el XML viejo en vez de armarlo de nuevo | Solo se reutiliza el XML si está pendiente de envío |

El **módulo puente** `pe_edi_sunat_stock` es un patrón propio de la arquitectura plugin de Odoo (como `sale_stock`). Odoo
lo instala solo cuando ya están instaladas sus dos dependencias, `pe_edi_sunat` y `stock`. Así la Facturación
Electrónica funciona sin Inventario, y la integración con Inventario aparece sola el día que se instala.

### 6. Prueba automatizada

[`tests/prueba_e2e_sunat.py`](../tests/prueba_e2e_sunat.py) repite todo lo anterior en una base nueva, con **29
verificaciones**:

- empresa peruana con certificado;
- numeración `F001-00000001`;
- firma XML verificada de forma independiente al addon;
- QR, representación impresa y PLE;
- usuario facturador;
- envío a SUNAT Beta con CDR de aceptación;
- boleta con líneas gravadas, exoneradas, inafectas y sin impuesto;
- reenvío tras un error;
- ventas del POS hechas por un cajero sin permisos contables.

También se comprobó a mano que las 31 pantallas de los plugins abren sin errores, que el POS funciona en un navegador
real (Chromium) y que la instalación no deja advertencias en el log.

### 7. Instalación y configuración en la base `odoo_docker`

- Se instalaron los tres módulos. El puente se instaló solo, porque la base ya tenía Inventario.
- La empresa de demostración **PE Company** (RUC `10071037199`, plan contable peruano) se configuró para el ambiente
  **Beta**:
  - certificado autofirmado de pruebas, credenciales públicas `MODDATOS` / `moddatos`;
  - diarios *Facturas F001* y *Boletas B001*;
  - punto de venta **Caja SUNAT**: emite Boleta o Factura al cobrar, con *Consumidor Final* como cliente genérico;
  - **IGV 18 %** en los 29 productos del POS que no tenían impuesto en esa empresa.

  Desde ahora esa configuración está en [`scripts/configurar_sunat_beta.py`](../scripts/configurar_sunat_beta.py).
- Resultado:
  - **F001-00000001** fue aceptada por SUNAT Beta (CDR 0).
  - **B001-00000001**, vendida en Caja SUNAT, fue rechazada al principio (error 2377), porque los productos de
    demostración no tenían impuesto. Esa venta reveló los errores B10 y B11. Tras corregirlos se reenvió y fue
    aceptada.

### 8. Documentación

| Documento | Contenido |
|---|---|
| [`README.md`](../README.md) | Despliegue, configuración, uso, verificación, problemas frecuentes |
| [`ARQUITECTURA_PLUGIN.md`](ARQUITECTURA_PLUGIN.md) | Patrón microkernel, cómo lo implementa Odoo, contrato, puntos de extensión con código real, decisiones y costos |
| [`PORT_ODOO19.md`](../plugins/l10n_pe_accounting_pro/PORT_ODOO19.md) | Cada cambio A1–A6 y B1–B11 con archivo, causa y cómo se detectó |
| [`port-odoo19.patch`](port-odoo19.patch) | Diff completo contra el original (24 archivos) |
| Esta guía | Qué se hizo y cómo replicarlo |

---

## Parte 2. Cómo replicarlo

| Ruta | Sirve para |
|---|---|
| [**A. Desde este repositorio**](#ruta-a-desde-este-repositorio) | Levantar el resultado final y probarlo |
| [**B. Desde cero**](#ruta-b-desde-cero-repositorio-del-docente--parche) | Rehacer la integración a partir del repositorio del docente y comprobar que el port es reproducible |

### Requisitos

- **Docker Desktop**, con Docker Compose v2.
- **Git**.
- El puerto **8010** libre.
- **Internet**, para descargar las imágenes y enviar comprobantes a SUNAT Beta.

Los comandos funcionan igual en **PowerShell** y en **Git Bash**. Donde hay diferencias se indican las dos versiones.

### Ruta A. Desde este repositorio

#### A1. Clonar y levantar

```bash
git clone https://github.com/anyeloenrique74-hue/Oddo-Docker.git
cd Oddo-Docker
docker compose up -d
docker compose ps
```

✔ **Debe verse:** `db` y `odoo` en estado `healthy`. La primera vez se descargan las imágenes y puede tardar unos
minutos.

#### A2. Crear una base con los plugins

```bash
docker compose run --rm odoo odoo -d demo_sunat --with-demo --load-language=es_PE -i pe_edi_sunat,l10n_pe_accounting_pro,pe_pos_edi_sunat --stop-after-init
docker compose restart odoo
```

| Opción | Para qué |
|---|---|
| `--with-demo` | Carga datos de demostración, entre ellos **PE Company**: una empresa peruana con RUC, plan contable e IGV. Sin esta opción hay que crear una empresa peruana a mano |
| `--load-language=es_PE` | Instala el español (Perú), que queda como idioma del administrador |
| `-i ...` | Instala los tres plugins. Odoo instala solo sus dependencias (`l10n_pe`, `point_of_sale`, `stock`…) y el módulo puente `pe_edi_sunat_stock` |

✔ **Debe verse:** el comando termina sin errores en uno o dos minutos.

> **Alternativa desde el navegador:**
> 1. Abre http://localhost:8010/web/database/manager y pulsa **Create Database**.
> 2. Escribe la contraseña maestra (`admin_passwd` de `config/odoo.conf`), el nombre de la base, el correo y la
>    contraseña del administrador y el idioma.
> 3. Marca **Demo Data**.
> 4. Ya dentro, entra a **Aplicaciones**, busca "SUNAT" e instala los módulos.

#### A3. Entrar a Odoo

1. Abre http://localhost:8010 e inicia sesión con usuario `admin` y contraseña `admin`. Son las credenciales por
   defecto de las bases creadas desde la terminal.
2. En el selector de empresas (arriba a la derecha) activa **PE Company**.

✔ **Debe verse:** Odoo en español y las aplicaciones **Facturación Electrónica SUNAT** y **Contabilidad Perú** en el menú
principal.

#### A4. Configurar el ambiente Beta de SUNAT

**Opción 1: un comando (recomendada).** Ejecuta el script sobre la base creada.

En Git Bash:

```bash
docker compose run --rm -T odoo odoo shell -d demo_sunat --no-http --log-level=warn < scripts/configurar_sunat_beta.py
```

En PowerShell:

```powershell
Get-Content -Raw scripts/configurar_sunat_beta.py | docker compose run --rm -T odoo odoo shell -d demo_sunat --no-http --log-level=warn
```

✔ **Debe verse** (salida real en una base nueva):

```text
1. Empresa: PE Company | RUC 10071037199
2. Certificado: Certificado de pruebas (Beta) (valid, vence 2028-12-04 16:31:25) | ambiente Beta | usuario SOL MODDATOS
3. Diarios: Facturas F001, Boletas B001, Efectivo
4. IGV 18% asignado a 29 productos del POS que no tenían impuesto
5. Punto de venta: Caja SUNAT | boletas Boletas B001 | facturas Facturas F001 | cliente genérico Consumidor Final
6. Factura F001-00000001 | total 59.00 | SUNAT: accepted | CDR 0 - La Factura numero F001-00000001, ha sido aceptada

LISTO. En Odoo cambia a la empresa 'PE Company' con el selector de empresas.
```

El script se puede ejecutar varias veces sin duplicar nada. Sin Internet, agrega `-e ENVIAR_SUNAT=0` después de `-T`:
genera y firma la factura, pero no la envía.

**Opción 2: a mano, desde Odoo.** Con **PE Company** activa:

1. **Certificado de pruebas.** Genera uno autofirmado; SUNAT Beta acepta cualquiera:

   ```bash
   docker compose exec odoo bash -c "cd /tmp && openssl req -x509 -newkey rsa:2048 -nodes -days 730 -subj '/CN=CERTIFICADO DE PRUEBAS BETA' -keyout beta.key -out beta.crt && openssl pkcs12 -export -inkey beta.key -in beta.crt -out pruebas-beta.pfx -passout pass:beta"
   docker compose cp odoo:/tmp/pruebas-beta.pfx ./pruebas-beta.pfx
   ```

   En **Facturación Electrónica SUNAT → Configuración → Certificados digitales → Nuevo**, sube `pruebas-beta.pfx` con
   contraseña `beta` y pulsa **Validar certificado**. ✔ El certificado queda *válido*.
2. **Ajustes.** En **Facturación Electrónica SUNAT → Configuración → Ajustes**:
   - *Ambiente SUNAT*: **Beta / Homologación**;
   - *Certificado digital activo*: el que acabas de subir;
   - *Usuario SOL*: `MODDATOS`;
   - *Clave SOL*: `moddatos`.

   Pulsa **Guardar**.
3. **Diarios.** En **Facturación → Configuración → Diarios → Nuevo**, crea *Facturas F001*:
   - *Tipo*: **Ventas**;
   - *Código*: `F001`;
   - activa **¿Usa Documentos?**;
   - *Serie SUNAT*: `F001`.

   Repite para *Boletas B001* con la serie `B001`.
4. **Impuestos de los productos.** En cada producto que vayas a vender, *Impuestos de venta* = **IGV 18%**. Un
   producto sin impuesto se declara a SUNAT como inafecto.
5. **Punto de venta.** En **Punto de venta → Configuración → Punto de venta**, crea o abre la caja de PE Company. En la
   sección *Facturación Electrónica SUNAT* completa:
   - *Diario SUNAT para Boleta*: Boletas B001;
   - *Diario SUNAT para Factura*: Facturas F001;
   - *Cliente genérico para Boleta*: Consumidor Final;
   - activa *Enviar a SUNAT automáticamente al cobrar*.

   Verifica que la caja tenga al menos un método de pago.

#### A5. Emitir comprobantes y comprobar

| Qué | Cómo | ✔ Debe verse |
|---|---|---|
| **Factura** | **Facturación → Clientes → Facturas → Nuevo**. Datos: cliente con RUC (el script crea *CLIENTE DEMO SUNAT S.A.C.*), *Diario* Facturas F001, *Tipo de Documento* Factura y un producto con IGV. **Confirmar**, luego **Generar y enviar a SUNAT** | Pestaña **SUNAT**: estado *Aceptado por SUNAT*, CDR `0` "ha sido aceptada", hash, QR y botones *Descargar XML* y *Descargar CDR* |
| **Boleta** | Igual, con un cliente con DNI y el diario Boletas B001 | Número `B001-…` aceptado |
| **Venta en el POS** | **Punto de venta** → **Caja SUNAT** → abrir caja, vender un producto, cobrar en efectivo y **Validar** | Ticket con *Comprobante SUNAT: B001-…*, el QR y la leyenda "Representación impresa del comprobante electrónico". Con un cliente con RUC sale Factura `F001-…` |
| **Registro de Ventas** | **Contabilidad Perú → PLE (Compras / Ventas) → Registro de Ventas e Ingresos** | Las facturas, boletas y ventas del POS aparecen en el registro |

Si el ticket dice *"Aún no confirmado por SUNAT"*, el comprobante quedó en *Error* o *Rechazado*. La causa está en la
pestaña SUNAT de la factura: abre la orden del POS y luego su factura. Corrige la causa y pulsa **Generar y enviar a
SUNAT**.

#### A6. Prueba automatizada (opcional)

Corre en una base aparte, `prueba_sunat`, y no toca la base de la demostración.

En Git Bash:

```bash
docker compose run --rm odoo odoo -d prueba_sunat -i pe_edi_sunat,l10n_pe_accounting_pro,pe_pos_edi_sunat --stop-after-init
docker compose run --rm -T odoo odoo shell -d prueba_sunat --no-http --log-level=warn < tests/prueba_e2e_sunat.py
docker compose exec db dropdb -U odoo --force prueba_sunat
```

En PowerShell, la segunda línea es:

```powershell
Get-Content -Raw tests/prueba_e2e_sunat.py | docker compose run --rm -T odoo odoo shell -d prueba_sunat --no-http --log-level=warn
```

✔ **Debe verse:** cada verificación con `[OK]` y, al final, `RESULTADO: 29 verificaciones OK`.

#### A7. Limpiar

```bash
docker compose exec db dropdb -U odoo --force demo_sunat   # borra solo la base de la demostración
docker compose down                                         # detiene los contenedores y conserva los datos
```

`docker compose down -v` borra **todos** los datos, con todas las bases y adjuntos.

### Ruta B. Desde cero: repositorio del docente + parche

Esta ruta rehace la integración **a partir del despliegue original** (commit `52272bc`, sin plugins) y del
**repositorio del docente**. Así se comprueba que la carpeta `plugins/` es exactamente "el addon original + el parche
documentado". Los mismos pasos sirven para agregar el addon a otro despliegue de Odoo 19 con Docker.

> Si la Ruta A está levantada, detenla antes con `docker compose down` en su carpeta: las dos usan el puerto 8010.

#### B1. Partir del despliegue original

```bash
git clone https://github.com/anyeloenrique74-hue/Oddo-Docker.git oddo-replica
cd oddo-replica
git switch -c replica 52272bc
```

`52272bc` es el commit del Parcial 3 **antes** de agregar el plugin: solo tiene `docker-compose.yml`, `config/` y el
README.

#### B2. Traer el addon original del docente

```bash
git clone https://github.com/luissalvador1987/l10n_pe_accounting_pro.git plugins/l10n_pe_accounting_pro
git -C plugins/l10n_pe_accounting_pro checkout d9318da
```

Borra la carpeta `.git` del addon, para que quede como código copiado y no como un repositorio dentro de otro.

En Git Bash:

```bash
rm -rf plugins/l10n_pe_accounting_pro/.git
```

En PowerShell:

```powershell
Remove-Item -Recurse -Force plugins/l10n_pe_accounting_pro/.git
```

`d9318da` es el último commit de la rama `18.0` cuando se hizo el trabajo; se fija para que el parche aplique siempre.

#### B3. Aplicar el port a Odoo 19

Trae el parche y el módulo puente desde la rama principal y aplica el parche:

```bash
git checkout main -- docs/port-odoo19.patch addons/pe_edi_sunat_stock
git apply --check --directory=plugins/l10n_pe_accounting_pro docs/port-odoo19.patch
git apply --directory=plugins/l10n_pe_accounting_pro docs/port-odoo19.patch
```

✔ **Debe verse:** ningún mensaje. Si `git apply --check` muestra errores, el addon no está en el commit `d9318da`.

> `git apply` debe ejecutarse **desde la raíz del repositorio**. La opción `--directory` indica dónde está el addon.

#### B4. Registrar los plugins en el núcleo

Haz en `docker-compose.yml` y `config/odoo.conf` los cambios del [paso 2 de la parte 1](#2-preparación-del-despliegue-para-recibir-plugins).
Lo indispensable es:

- montar `./plugins:/mnt/plugins:ro`;
- agregar `/mnt/plugins/l10n_pe_accounting_pro` a `addons_path`.

Los *healthcheck* y `http_interface` son recomendables. Para copiar los dos archivos tal como quedaron en este proyecto:

```bash
git checkout main -- docker-compose.yml config/odoo.conf
```

#### B5. Comprobar que el resultado es idéntico a este repositorio

```bash
git add -A plugins addons
git diff --cached --stat main -- plugins addons
```

✔ **Debe verse** solo esto:

```text
 plugins/l10n_pe_accounting_pro/PORT_ODOO19.md | 62 ---------------------------
 1 file changed, 62 deletions(-)
```

Es decir, el código es idéntico al de este repositorio. La única diferencia es `PORT_ODOO19.md`, que es documentación
del port y no código.

#### B6. Levantar, instalar y configurar

Desde aquí, sigue la Ruta A desde el paso [A1](#a1-clonar-y-levantar), a partir de `docker compose up -d`. El script
`scripts/configurar_sunat_beta.py` no existe en el commit original: tráelo igual que los demás archivos, o configura a
mano.

```bash
git checkout main -- scripts/configurar_sunat_beta.py
```

---

## Problemas frecuentes al replicar

| Síntoma | Causa | Qué hacer |
|---|---|---|
| `port is already allocated` | Otro proceso, u otra copia de este proyecto, usa el puerto 8010 | Detén la otra copia (`docker compose down`) o cambia el puerto en `docker-compose.yml` (`"8011:8069"`) |
| `No hay ninguna empresa con país fiscal Perú` al correr el script | La base se creó sin `--with-demo` | Crea la base con `--with-demo`, o crea una empresa peruana con RUC y el plan contable peruano |
| El script o la prueba fallan en PowerShell con `<` | PowerShell no admite redirección de entrada | Usa la versión con `Get-Content -Raw ... \|` |
| `git apply` muestra "Skipped patch" | Se ejecutó desde una subcarpeta y no desde la raíz del repositorio | Ejecútalo desde la carpeta que contiene `docker-compose.yml` |
| Los módulos no aparecen en Aplicaciones | Falta reiniciar Odoo o actualizar la lista de aplicaciones | `docker compose restart odoo`, luego en modo desarrollador **Aplicaciones → Actualizar lista de aplicaciones** |
| SUNAT rechaza con error 2377 | Se usa una versión del addon sin la corrección B10 | Verifica que el parche se aplicó (paso B5) |
| La factura queda en *Error* | Sin Internet, o SUNAT Beta no responde | Revisa el mensaje en la pestaña SUNAT y pulsa **Generar y enviar a SUNAT** de nuevo |

Más casos en la sección *Solución de problemas* del [README](../README.md#solución-de-problemas).

## Limitaciones conocidas

- **Guía de Remisión Electrónica:** en Beta solo se puede generar y firmar su XML. SUNAT recibe las guías por una API
  REST que exige credenciales reales del Menú SOL (*Client ID* y *Client Secret*). No existen credenciales públicas de
  prueba, y el servicio SOAP de pruebas para guías las rechaza con el error 0306.
- **Producción:** el certificado autofirmado y `MODDATOS` solo sirven en Beta. Para emitir comprobantes reales se
  necesitan:
  - el certificado digital de la empresa;
  - un usuario secundario SOL con perfil de emisor electrónico;
  - cambiar el ambiente a *Producción*.
- **Licencia:** el addon es obra de su autor (Designweblp), bajo licencia OPL-1. Se incluye con fines académicos, como
  pide la tarea.
