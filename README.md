# Despliegue de Odoo 19 con Docker Compose: Arquitectura Plugin y Facturación Electrónica SUNAT

Despliegue local de **Odoo 19.0 (Community)** con **PostgreSQL 16** en Docker Compose (Parcial 3). Odoo se sirve
en **http://localhost:8010**.

Sobre este despliegue se aplicó la **arquitectura plugin**: la imagen oficial de Odoo es el núcleo y no se modifica.
Toda funcionalidad nueva entra como plugin (módulo de Odoo) cargado desde carpetas del proyecto. Con este mecanismo
se agregó la **Facturación Electrónica SUNAT** del paquete
[`l10n_pe_accounting_pro`](https://github.com/luissalvador1987/l10n_pe_accounting_pro), portado de Odoo 18 a Odoo 19.

| Documento | Contenido |
|---|---|
| [`docs/GUIA_REPLICACION.md`](docs/GUIA_REPLICACION.md) | **Qué se hizo y cómo replicarlo**, paso a paso: desde este repositorio o desde cero con el repositorio del docente |
| [`docs/ARQUITECTURA_PLUGIN.md`](docs/ARQUITECTURA_PLUGIN.md) | **La arquitectura plugin**: patrón microkernel, cómo lo implementa Odoo, plugins del despliegue, contrato, puntos de extensión con código real, ciclo de vida, decisiones y costos |
| [`plugins/l10n_pe_accounting_pro/PORT_ODOO19.md`](plugins/l10n_pe_accounting_pro/PORT_ODOO19.md) | Qué se cambió del addon original para Odoo 19 y qué errores se corrigieron |
| [`docs/port-odoo19.patch`](docs/port-odoo19.patch) | Diff completo contra el repositorio original |
| [`scripts/configurar_sunat_beta.py`](scripts/configurar_sunat_beta.py) | Configura en un paso una empresa peruana para el ambiente Beta de SUNAT |
| [`tests/prueba_e2e_sunat.py`](tests/prueba_e2e_sunat.py) | Prueba automatizada de punta a punta (29 verificaciones) |

## Equipo

| N° | Apellidos y nombres | Participación |
|---|---|---|
| 1 | **Flores Juanan, Zahir Kevin** | Integrante · **Contribuyente del repositorio** |
| 2 | Enrique Debarbiere, Darikson Anyelo | Integrante |
| 3 | Vasquez Serafin, Nicol Angely | Integrante |
| 4 | Campos Flores, Andrea Elida | Integrante |
| 5 | Diaz Guzman, Geraldine Nicole | Integrante |

## Estructura del proyecto

```
Oddo-Docker/
├── docker-compose.yml          # Servicios db y odoo (núcleo + montaje de plugins)
├── config/
│   └── odoo.conf               # addons_path: dónde busca plugins el núcleo
├── addons/                     # Plugins PROPIOS  → /mnt/extra-addons
│   └── pe_edi_sunat_stock/     #   Módulo puente Guía de Remisión ↔ Inventario (auto_install)
├── plugins/                    # Plugins de TERCEROS (solo lectura) → /mnt/plugins
│   └── l10n_pe_accounting_pro/ #   Paquete del docente, portado a Odoo 19
│       ├── pe_edi_sunat/       #     Facturación Electrónica SUNAT (XML UBL 2.1, firma, envío, CDR)
│       ├── l10n_pe_accounting_pro/  # Contabilidad Perú (PLE, detracciones, percepciones, activos…)
│       ├── pe_pos_edi_sunat/   #     Boleta/Factura electrónica desde el Punto de Venta
│       └── PORT_ODOO19.md      #     Registro de cambios del port
├── docs/                       # Arquitectura, guía de replicación, diff del port y capturas
├── scripts/
│   └── configurar_sunat_beta.py  # Configuración del ambiente Beta en un paso
└── tests/
    └── prueba_e2e_sunat.py     # Prueba de punta a punta contra SUNAT Beta
```

## Requisitos

- Docker Desktop (con Docker Compose v2).
- El puerto **8010** libre en el equipo anfitrión.
- Acceso a Internet, solo si se envían comprobantes a SUNAT (ambiente Beta o Producción).

## Arquitectura

```mermaid
flowchart LR
    NAV["Navegador"] -->|"localhost:8010"| ODOO
    subgraph COMPOSE["docker compose · red oddo-docker_default"]
        ODOO["odoo · odoo:19.0 · :8069<br/>NÚCLEO"]
        DB[("db · postgres:16 · :5432")]
        ODOO -->|"db:5432<br/>(espera a que db esté healthy)"| DB
    end
    CONF["./config"] -.->|"/etc/odoo"| ODOO
    ADD["./addons<br/>plugins propios"] -.->|"/mnt/extra-addons"| ODOO
    PLG["./plugins<br/>plugins de terceros"] -.->|"/mnt/plugins (solo lectura)"| ODOO
    VW[("odoo-web-data<br/>filestore")] -.->|"/var/lib/odoo"| ODOO
    VD[("odoo-db-data")] -.-> DB
    ODOO ==>|"HTTPS / SOAP"| SUNAT["SUNAT<br/>Beta / Producción"]
```

Los dos contenedores comparten la red `oddo-docker_default` que crea Compose. Odoo encuentra la base de datos por el
nombre del servicio (`db`). PostgreSQL **no** publica su puerto al anfitrión: solo Odoo puede acceder a él.

### Arquitectura plugin en una tabla

| Elemento del patrón | En este despliegue |
|---|---|
| **Núcleo** | Imagen oficial `odoo:19.0`, sin modificaciones |
| **Plugins** | Módulos de Odoo: carpetas con `__manifest__.py` |
| **Descubrimiento** | `addons_path` en `config/odoo.conf` |
| **Contrato** | `__manifest__.py`: versión `19.0.x`, `depends`, `data`, `assets`, `auto_install` |
| **Registro** | Tabla `ir_module_module` y el `Registry` del ORM de cada base |
| **Puntos de extensión** | Herencia de modelos (`_inherit` + `super()`), de vistas (XPath), de reportes QWeb, `patch()` JS y plantillas OWL del POS, grupos de seguridad |

```mermaid
flowchart BT
    edi["pe_edi_sunat"] --> l10npe["l10n_pe (Odoo)"] --> account["account (Odoo)"]
    pro["l10n_pe_accounting_pro"] --> edi
    ppos["pe_pos_edi_sunat"] --> edi
    ppos --> pos["point_of_sale (Odoo)"]
    bridge["pe_edi_sunat_stock<br/>auto_install"] -.-> edi
    bridge -.-> stock["stock (Odoo)"]
```

El detalle completo, con diagramas de secuencia y estados, está en [`docs/ARQUITECTURA_PLUGIN.md`](docs/ARQUITECTURA_PLUGIN.md).

## Configuración

### Servicio `db` (PostgreSQL 16)

| Parámetro | Valor | Propósito |
|---|---|---|
| Imagen | `postgres:16` | Motor de base de datos |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` | `odoo` / `odoo` | Usuario con el que se conecta Odoo |
| `POSTGRES_DB` | `postgres` | Base inicial; Odoo crea sus propias bases |
| `PGDATA` | `/var/lib/postgresql/data/pgdata` | Subcarpeta de datos dentro del volumen |
| Volumen | `odoo-db-data` | Persistencia de las bases de datos |
| `healthcheck` | `pg_isready` cada 10 s, 5 reintentos | Indica cuándo PostgreSQL acepta conexiones |
| `restart` | `unless-stopped` | Se reinicia solo, salvo que se detenga a mano |

### Servicio `odoo` (Odoo 19.0, el núcleo)

| Parámetro | Valor | Propósito |
|---|---|---|
| Imagen | `odoo:19.0` | Imagen oficial de Odoo Community: el **núcleo** |
| Puertos | `8010:8069` | Odoo escucha en 8069 dentro del contenedor y se publica en el 8010 del anfitrión |
| `HOST` / `USER` / `PASSWORD` | `db` / `odoo` / `odoo` | Conexión a PostgreSQL (el entrypoint de la imagen los convierte en `--db_host`, `--db_user`, `--db_password`) |
| `depends_on` | `db` con `condition: service_healthy` | Odoo arranca solo cuando PostgreSQL ya acepta conexiones |
| Volumen `odoo-web-data` | `/var/lib/odoo` | Filestore (adjuntos: XML firmados, CDR, certificados) y sesiones |
| Bind mount `./config` | `/etc/odoo` | Reemplaza la configuración por defecto de la imagen |
| Bind mount `./addons` | `/mnt/extra-addons` | **Plugins propios** |
| Bind mount `./plugins` | `/mnt/plugins` (`:ro`) | **Plugins de terceros**, en solo lectura: el contenedor no puede modificarlos |
| `healthcheck` | `curl /web/health` cada 30 s | `docker compose ps` muestra `healthy` cuando Odoo responde |
| `restart` | `unless-stopped` | Igual que `db` |

### `config/odoo.conf`

```ini
[options]
addons_path = /mnt/extra-addons,/mnt/plugins/l10n_pe_accounting_pro
admin_passwd = <contraseña maestra>
http_interface = 0.0.0.0
```

- **`addons_path`**: el **registro de carpetas de plugins**. Cada ruta es una carpeta donde Odoo busca módulos:
  `/mnt/extra-addons` (plugins propios) y `/mnt/plugins/l10n_pe_accounting_pro` (paquete de Facturación Electrónica).
  Los módulos estándar de Odoo se siguen cargando.
- **`admin_passwd`**: es la **contraseña maestra**. El gestor de bases de datos (`/web/database/manager`) la pide para
  crear, duplicar, respaldar, restaurar o eliminar bases. No es la contraseña del usuario administrador de Odoo.
- **`http_interface`**: dentro del contenedor, Odoo debe escuchar en todas las interfaces para que funcione el mapeo
  `8010:8069`. Se declara de forma explícita porque Odoo 19 avisa que en la versión 20 el valor por defecto pasará a
  `127.0.0.1`.

Los datos de conexión a PostgreSQL no están en este archivo porque llegan por las variables de entorno del servicio `odoo`.

> **Nota:** este `odoo.conf` reemplaza al de la imagen y no define `data_dir`. Por eso Odoo guarda el filestore en
> `/var/lib/odoo/.local/share/Odoo/filestore/`, que sigue dentro del volumen `odoo-web-data`, así que los datos persisten.

### Volúmenes

| Volumen (nombre real en Docker) | Contenido |
|---|---|
| `oddo-docker_odoo-db-data` | Datos de PostgreSQL (todas las bases de Odoo) |
| `oddo-docker_odoo-web-data` | Filestore y sesiones de Odoo |

El prefijo `oddo-docker_` viene del nombre de la carpeta del proyecto.

## Puesta en marcha

Desde la carpeta del proyecto:

```bash
docker compose up -d
docker compose ps        # esperar a que ambos servicios digan "healthy"
```

La primera vez se descargan las imágenes. Después:

1. Abre **http://localhost:8010**.
2. Si no existe ninguna base de datos, Odoo muestra el formulario para crearla. Escribe la contraseña maestra
   (`admin_passwd`), el nombre de la base, el correo y la contraseña del administrador, el idioma y el país.
3. Inicia sesión con el correo y la contraseña del administrador que acabas de definir.

**Estado actual:** la base **`odoo_docker`** ya tiene instalados los plugins de Facturación Electrónica. La empresa
**PE Company** está configurada para el ambiente **Beta** de SUNAT, con certificado de pruebas, credenciales `MODDATOS`,
diarios *Facturas F001* y *Boletas B001* y el punto de venta **Caja SUNAT**. Para emitir, cambia a esa empresa con el
selector de empresas.

## Facturación Electrónica SUNAT

### Qué agrega cada plugin

| Plugin | Funcionalidad |
|---|---|
| `pe_edi_sunat` | Certificado digital `.pfx`; XML UBL 2.1 de Factura (01), Boleta (03), Nota de Crédito (07) y de Débito (08); firma XMLDSig; envío directo al web service de SUNAT (sin OSE ni PSE); lectura de la CDR; QR y representación impresa; Guía de Remisión Electrónica con consulta de su ticket (su envío requiere credenciales reales; ver la nota del ambiente Beta). |
| `l10n_pe_accounting_pro` | Registro de Ventas y Registro de Compras (PLE), detracciones (SPOT), retenciones y percepciones de IGV, activos fijos, cierre mensual, estados financieros, PLAME. |
| `pe_pos_edi_sunat` | Al cobrar en el Punto de Venta emite Boleta (cliente con DNI) o Factura (cliente con RUC), la envía a SUNAT e imprime número y QR en el ticket. |
| `pe_edi_sunat_stock` (propio) | Vincula la Guía de Remisión con un albarán de Inventario y precarga destinatario, mercadería y peso. Se instala solo cuando existen `pe_edi_sunat` y `stock`. |

### Instalar en una base nueva

```bash
docker compose run --rm odoo odoo -d <base> -i pe_edi_sunat,l10n_pe_accounting_pro,pe_pos_edi_sunat --stop-after-init
docker compose restart odoo
```

También se puede hacer desde **Aplicaciones**: buscar "SUNAT" o "Perú" e instalar. Las dependencias (`l10n_pe`,
`account`, `point_of_sale`…) y los módulos puente se instalan solos.

### Configurar el ambiente de pruebas (Beta)

El ambiente Beta de SUNAT acepta cualquier certificado y las credenciales públicas `MODDATOS` / `moddatos`. No requiere
RUC real ni Clave SOL.

> **Ruta rápida:** [`scripts/configurar_sunat_beta.py`](scripts/configurar_sunat_beta.py) hace los pasos 2 a 5 en un solo
> comando (y asigna el IGV a los productos del POS). Ver [`docs/GUIA_REPLICACION.md`](docs/GUIA_REPLICACION.md).

1. **Empresa:** país Perú, plan contable peruano (PCGE) y RUC.
2. **Certificado de pruebas:** se puede generar uno autofirmado (OpenSSL viene en el contenedor de Odoo):
   ```bash
   docker compose exec odoo bash -c "cd /tmp && openssl req -x509 -newkey rsa:2048 -nodes -days 730 -subj '/CN=CERTIFICADO DE PRUEBAS BETA' -keyout beta.key -out beta.crt && openssl pkcs12 -export -inkey beta.key -in beta.crt -out pruebas-beta.pfx -passout pass:beta"
   docker compose cp odoo:/tmp/pruebas-beta.pfx ./pruebas-beta.pfx
   ```
   Súbelo en **Facturación Electrónica SUNAT → Configuración → Certificados digitales** (contraseña `beta`) y pulsa **Validar**.
3. **Ajustes** (**Facturación Electrónica SUNAT → Configuración → Ajustes**): ambiente **Beta**, el certificado, usuario
   SOL `MODDATOS` y clave `moddatos`.
4. **Diarios de venta** (**Facturación → Configuración → Diarios**): uno para Facturas con serie `F001` y otro para
   Boletas con serie `B001`, ambos de tipo *Ventas* y con *¿Usa Documentos?* activado.
> **Guía de Remisión Electrónica (GRE):** en Beta se puede crear la guía, vincularla a un albarán y **generar y firmar
> su XML**, pero no enviarla. SUNAT recibe las guías por una API REST que exige un *Client ID* y un *Client Secret* que
> cada empresa genera en su Menú SOL con su RUC real; no existen credenciales públicas de prueba como `MODDATOS`. El
> servicio SOAP de pruebas para guías es del formato anterior y rechaza estas guías (error 0306). El autor del plugin
> indica que este flujo no se probó en vivo. Con credenciales reales se configuran en **Facturación Electrónica SUNAT →
> Configuración → Ajustes**, sección *Guía de Remisión Electrónica (GRE)*, y el envío ya es en Producción.

5. **Punto de venta** (opcional; **Punto de venta → Configuración → Punto de venta**, abrir o crear la caja de la empresa
   peruana, sección *Facturación Electrónica SUNAT*): diario de Boletas, diario de Facturas y cliente genérico para
   ventas sin identificar.

### Emitir

- **Desde Facturación** (**Facturación → Clientes → Facturas**): crea la factura en el diario F001 (cliente con RUC) o
  B001 (cliente con DNI), confírmala y pulsa
  **Generar y enviar a SUNAT**. La pestaña **SUNAT** muestra el estado, la respuesta (CDR), el hash, el XML firmado y el QR.
- **Desde el Punto de Venta:** abre el POS **Caja SUNAT** (de *PE Company*) y cobra normalmente. Al validar el pago se emite
  y envía el comprobante, y el ticket sale con el número SUNAT y el QR. Los POS de demostración *Mueblería*, *Tienda de ropa*
  y *Panadería* pertenecen a otra empresa y no emiten comprobantes SUNAT.
- **Impuestos de los productos:** cada producto debe tener su impuesto peruano (normalmente *IGV 18%*). Un producto sin
  impuesto se declara a SUNAT como **inafecto** (sin IGV), que es correcto solo para bienes o servicios realmente inafectos.
- **Si un comprobante queda en *Error* o *Rechazado*:** corrige la causa que indica la pestaña SUNAT y pulsa **Generar y
  enviar a SUNAT** (arma un XML nuevo). **Reintentar envío a SUNAT** reenvía el mismo XML, útil tras un corte de red.

| Factura aceptada por SUNAT Beta (CDR 0) | Ticket del POS |
|---|---|
| ![Factura aceptada](docs/img/factura-aceptada-sunat.png) | <img src="docs/img/ticket-pos-sunat.png" alt="Ticket del POS" width="260"> |

> **Producción:** requiere el certificado digital real de la empresa, un usuario secundario SOL con perfil de emisor
> electrónico y cambiar el ambiente a *Producción*. Antes, conviene emitir en Beta todos los tipos de comprobante que
> se usarán.

## Verificación

El script [`tests/prueba_e2e_sunat.py`](tests/prueba_e2e_sunat.py) prueba todo de punta a punta en una base
**de prueba** (no toca `odoo_docker`):

```bash
docker compose run --rm odoo odoo -d prueba_sunat -i pe_edi_sunat,l10n_pe_accounting_pro,pe_pos_edi_sunat --stop-after-init
docker compose run --rm -T odoo odoo shell -d prueba_sunat --no-http < tests/prueba_e2e_sunat.py
docker compose exec db dropdb -U odoo prueba_sunat       # al terminar
```

Con `-e ENVIAR_SUNAT=0` después de `-T` se omite el envío a SUNAT (prueba sin Internet). PowerShell no admite `<`; ahí
la segunda línea es `Get-Content -Raw tests/prueba_e2e_sunat.py | docker compose run --rm -T odoo odoo shell -d prueba_sunat --no-http`.

| # | Qué verifica |
|---|---|
| 1 | Empresa peruana, certificado validado, admin con el grupo de FE |
| 2 | Serie SUNAT de 4 caracteres obligatoria, IGV 18 % de la localización |
| 3 | Factura `F001-…`: XML UBL 2.1 con **firma verificada de forma independiente** al módulo, QR, representación impresa y línea del PLE |
| 4 | Boleta `B001-…` |
| 5 | Un usuario con el grupo estándar *Facturación* (sin ser contador) publica y abre facturas |
| 6 | **Envío a SUNAT Beta y CDR de aceptación** de Factura y Boleta; boleta con líneas gravadas, exoneradas, inafectas y sin impuesto; reenvío de un comprobante que quedó en Error |
| 7 | **POS:** un cajero sin permisos contables vende; se emite Boleta o Factura según el cliente, se acepta en SUNAT, el ticket recibe el número y la venta queda en el PLE; el cajero no puede leer la Clave SOL. Una venta que no es comprobante SUNAT no imprime "Comprobante SUNAT" |

Resultado:

```text
RESULTADO: 29 verificaciones OK
```

Además se comprobó que las 31 pantallas y menús de los plugins abren sin errores, que el Punto de Venta funciona en un
navegador real (Chromium) sin errores de JavaScript, y que el log de Odoo queda sin advertencias tras instalar.

## Comandos útiles

| Acción | Comando |
|---|---|
| Iniciar | `docker compose up -d` |
| Ver estado (y salud) | `docker compose ps` |
| Ver logs de Odoo | `docker compose logs -f odoo` |
| Reiniciar Odoo (p. ej. tras cambiar `odoo.conf` o agregar un plugin) | `docker compose restart odoo` |
| Detener sin borrar datos | `docker compose down` |
| Abrir `psql` | `docker compose exec db psql -U odoo -d odoo_docker` |
| Ver plugins instalados | `docker compose exec db psql -U odoo -d odoo_docker -c "select name, state, latest_version from ir_module_module where name like 'pe\_%' or name like 'l10n_pe%'"` |
| Actualizar las imágenes | `docker compose pull && docker compose up -d` |

> ⚠️ `docker compose down -v` **elimina los volúmenes** y, con ellos, todas las bases de datos y los adjuntos.

## Agregar o actualizar plugins

1. **Plugin propio:** copia la carpeta del módulo (la que contiene `__manifest__.py`) dentro de `addons/`.
   **Paquete de terceros:** cópialo en `plugins/<paquete>/` y agrega `/mnt/plugins/<paquete>` a `addons_path`.
2. Verifica que `version` en `__manifest__.py` empiece por `19.0`; si no, Odoo lo marca como no instalable.
3. Reinicia Odoo: `docker compose restart odoo`.
4. En Odoo, activa el **modo desarrollador**, entra en **Aplicaciones → Actualizar lista de aplicaciones**, busca el
   módulo e instálalo.

Para actualizar un módulo ya instalado desde la terminal:

```bash
docker compose run --rm odoo odoo -d odoo_docker -u nombre_modulo --stop-after-init
docker compose restart odoo
```

## Respaldo y restauración

**Opción 1: desde el navegador.** Entra en http://localhost:8010/web/database/manager, usa **Backup** (formato *zip*,
que incluye el filestore) y luego **Restore**. Ambas acciones piden la contraseña maestra.

**Opción 2: desde la terminal** (PowerShell o Bash):

```bash
# Base de datos
docker compose exec -T db pg_dump -U odoo -Fc odoo_docker > odoo_docker.dump

# Filestore (adjuntos, incluidos los XML firmados, las CDR y los certificados)
docker compose cp odoo:/var/lib/odoo/.local/share/Odoo/filestore/odoo_docker ./filestore_odoo_docker
```

La carpeta `backups/` y los archivos `*.dump` están en `.gitignore`: contienen datos y no se suben al repositorio.

## Solución de problemas

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| `port is already allocated` al iniciar | Otro proceso usa el 8010 | Cambia el puerto del anfitrión en `ports` (p. ej. `"8011:8069"`) |
| El módulo no aparece en Aplicaciones | No se actualizó la lista, falta `__manifest__.py` o su carpeta no está en `addons_path` | Revisa la estructura, reinicia Odoo y usa **Actualizar lista de aplicaciones** |
| Log: `has an incompatible version, setting installable=False` | El plugin fue escrito para otra versión de Odoo | Hay que portarlo; ver [`PORT_ODOO19.md`](plugins/l10n_pe_accounting_pro/PORT_ODOO19.md) |
| Los cambios en `odoo.conf` no se aplican | Odoo solo lee la configuración al arrancar | `docker compose restart odoo` |
| El menú *Facturación Electrónica SUNAT* no aparece | El usuario no tiene el grupo de FE | **Ajustes → Usuarios**: asigna *Usuario* o *Administrador de Facturación Electrónica* |
| Un POS de otra empresa asigna "Consumidor Final" y obliga a facturar cada venta | El módulo estándar `l10n_pe_pos` aplica las reglas peruanas a toda empresa cuyo **país de la dirección** sea Perú. En la base actual, *My Company (San Francisco)* tiene Perú en la dirección, aunque su país fiscal sea EE. UU. | Usa **Caja SUNAT** para ventas peruanas, o corrige el país en **Ajustes → Empresas** |
| El ticket trae un segundo QR "¿Necesita factura?" | Es la **Autofacturación** estándar de Odoo (portal web), activa por defecto en cada empresa. No es el QR de SUNAT | Si no la usas: **Punto de Venta → Configuración → Ajustes → Autofacturación** (por empresa) |
| Guía de Remisión: "Configura Client ID/Secret de GRE…" al enviar | La GRE usa la API REST de SUNAT, que no tiene credenciales públicas de prueba | Ver la nota *Guía de Remisión Electrónica* en la configuración Beta: en pruebas se llega hasta "XML generado" |
| Comprobante en estado *Error* | Sin Internet, credenciales o certificado incorrectos | Revisa el mensaje en la pestaña SUNAT y **Facturación Electrónica SUNAT → Configuración → Registro técnico**; corrige y pulsa **Generar y enviar a SUNAT** de nuevo |

## Mejoras sugeridas

- **Sacar las credenciales del `docker-compose.yml`.** Mueve contraseñas como `odoo`/`odoo` a un archivo `.env` y no lo subas al repositorio.
- **Contraseña maestra fuerte.** Cambia `admin_passwd` antes de exponer el servidor fuera de `localhost`. Para que Odoo la guarde cifrada, cámbiala desde el gestor de bases de datos.
- **Fijar la versión exacta de la imagen** (p. ej. `odoo:19.0-AAAAMMDD`) para que `docker compose pull` no cambie la versión del núcleo sin aviso. En una arquitectura plugin es importante, porque los plugins dependen de la API interna del núcleo.
- **Producción:** pon un proxy inverso con HTTPS (Nginx o Caddy) delante de Odoo, activa `proxy_mode = True` y define `list_db = False` en `odoo.conf`.
- **Plugin upstream:** cuando el autor publique la rama `19.0` del paquete, reemplaza `plugins/l10n_pe_accounting_pro/` y compara con [`docs/port-odoo19.patch`](docs/port-odoo19.patch).

## Créditos y licencia

- Los plugins `pe_edi_sunat`, `l10n_pe_accounting_pro` y `pe_pos_edi_sunat` son obra de su autor (Designweblp), publicados en
  <https://github.com/luissalvador1987/l10n_pe_accounting_pro> bajo licencia **OPL-1** (Odoo Proprietary License; ver su
  `LICENSE` y `COPYRIGHT`, que se conservan). Se incluyen con fines académicos, como pide la tarea, con los cambios del port
  documentados.
- El módulo `pe_edi_sunat_stock`, la configuración del despliegue, la documentación y las pruebas son de este proyecto (LGPL-3),
  desarrollado por el equipo: Flores Juanan, Zahir Kevin (contribuyente); Enrique Debarbiere, Darikson Anyelo;
  Vasquez Serafin, Nicol Angely; Campos Flores, Andrea Elida; y Diaz Guzman, Geraldine Nicole.
