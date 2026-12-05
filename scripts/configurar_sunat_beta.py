"""Configura una empresa peruana de Odoo para emitir comprobantes en el ambiente Beta de SUNAT.

Es, en un solo paso, la configuración que se aplicó a la empresa "PE Company" de la base odoo_docker.
Se ejecuta con ``odoo shell`` sobre una base que ya tiene instalados los plugins:

    docker compose run --rm -T odoo odoo shell -d <base> --no-http < scripts/configurar_sunat_beta.py

En PowerShell, que no admite "<":

    Get-Content -Raw scripts/configurar_sunat_beta.py | docker compose run --rm -T odoo odoo shell -d <base> --no-http

Qué hace (se puede ejecutar varias veces: no duplica nada):
  1. Toma la primera empresa con país fiscal Perú (con datos de demostración, "PE Company").
  2. Crea y valida un certificado autofirmado de pruebas (SUNAT Beta acepta cualquiera) y configura el
     ambiente Beta con las credenciales públicas MODDATOS / moddatos.
  3. Crea los diarios de venta "Facturas F001" y "Boletas B001" con su serie SUNAT.
  4. Asigna el IGV 18 % a los productos del Punto de Venta que no tienen impuesto en esa empresa.
  5. Crea el punto de venta "Caja SUNAT", que emite Boleta o Factura al cobrar.
  6. Si la empresa aún no tiene una factura aceptada, emite una y la envía a SUNAT Beta
     (con -e ENVIAR_SUNAT=0 después de -T solo genera y firma el XML, sin Internet).

Solo para pruebas: el certificado autofirmado y MODDATOS no sirven en Producción.
"""
import base64
import datetime
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

ENVIAR_SUNAT = os.environ.get('ENVIAR_SUNAT', '1') != '0'

admin = env.ref('base.user_admin')
company = env['res.company'].search([('account_fiscal_country_id.code', '=', 'PE')], limit=1)
if not company:
    raise SystemExit("No hay ninguna empresa con país fiscal Perú. Crea la base con --with-demo (trae "
                     "'PE Company') o crea una empresa peruana con el plan contable peruano (PCGE).")
if company.l10n_pe_edi_environment == 'production':
    raise SystemExit("%s está en ambiente de Producción; este script es solo para Beta." % company.name)
admin.write({'company_ids': [(4, company.id)]})
env = env(user=admin, context=dict(env.context, allowed_company_ids=[company.id]))
company = env['res.company'].browse(company.id)
print("1. Empresa: %s | RUC %s" % (company.name, company.vat))

# 2) Certificado de pruebas y ambiente Beta
cert = company.l10n_pe_edi_certificate_id.filtered(lambda c: c.state == 'valid')
if not cert:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, '%s - PRUEBAS SUNAT BETA' % company.name)])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    crt = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(key.public_key())
           .serial_number(x509.random_serial_number()).not_valid_before(ahora - datetime.timedelta(days=1))
           .not_valid_after(ahora + datetime.timedelta(days=730)).sign(key, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(b'beta', key, crt, None,
                                                serialization.BestAvailableEncryption(b'beta123'))
    cert = env['pe.edi.certificate'].create({
        'name': 'Certificado de pruebas (Beta)', 'company_id': company.id, 'pfx_file': base64.b64encode(pfx),
        'pfx_filename': 'pruebas-beta.pfx', 'password': 'beta123', 'is_test': True})
    cert.action_validate()
company.write({'l10n_pe_edi_certificate_id': cert.id, 'l10n_pe_edi_environment': 'beta',
               'l10n_pe_edi_sol_user': 'MODDATOS', 'l10n_pe_edi_sol_password': 'moddatos'})
print("2. Certificado: %s (%s, vence %s) | ambiente Beta | usuario SOL MODDATOS" % (
    cert.name, cert.state, cert.date_end))

# 3) Diarios de venta con serie SUNAT (y uno de efectivo para el POS)
Journal = env['account.journal']


def diario(code, name, jtype, **vals):
    return Journal.search([('company_id', '=', company.id), ('code', '=', code)], limit=1) or Journal.create(
        dict(name=name, code=code, type=jtype, company_id=company.id, **vals))


j_fac = diario('F001', 'Facturas F001', 'sale', l10n_latam_use_documents=True, l10n_pe_edi_series='F001')
j_bol = diario('B001', 'Boletas B001', 'sale', l10n_latam_use_documents=True, l10n_pe_edi_series='B001')
j_caja = Journal.search([('company_id', '=', company.id), ('type', '=', 'cash')], limit=1) or \
    diario('CSH1', 'Efectivo', 'cash')
print("3. Diarios: %s, %s, %s" % (j_fac.name, j_bol.name, j_caja.name))

# 4) IGV 18 % en los productos del POS (un producto sin impuesto se declara inafecto)
igv = env['account.tax'].search([('company_id', '=', company.id), ('type_tax_use', '=', 'sale'),
                                 ('l10n_pe_edi_tax_code', '=', '1000'), ('amount', '=', 18)], limit=1)
if not igv:
    raise SystemExit("La empresa no tiene el impuesto IGV 18 % de la localización peruana (l10n_pe).")
productos = env['product.template'].with_company(company).search([
    ('available_in_pos', '=', True), ('type', '!=', 'combo'),
    '|', ('company_id', '=', False), ('company_id', '=', company.id)])
sin_igv = productos.filtered(lambda p: not p.taxes_id.filtered(lambda t: t.company_id == company))
sin_igv.write({'taxes_id': [(4, igv.id)]})
producto = env['product.product'].search([('default_code', '=', 'SUNAT-DEMO')], limit=1) or \
    env['product.product'].create({
        'name': 'Servicio de prueba SUNAT', 'default_code': 'SUNAT-DEMO', 'list_price': 50.0, 'type': 'consu',
        'company_id': company.id, 'available_in_pos': True, 'taxes_id': [(6, 0, igv.ids)]})
print("4. IGV 18%% asignado a %d productos del POS que no tenían impuesto" % len(sin_igv))

# 5) Punto de venta con Facturación Electrónica
efectivo = env['pos.payment.method'].search([('company_id', '=', company.id), ('journal_id', '=', j_caja.id)],
                                            limit=1) or env['pos.payment.method'].create(
    {'name': 'Efectivo', 'journal_id': j_caja.id, 'company_id': company.id})
dni = env['l10n_latam.identification.type'].search([('l10n_pe_vat_code', '=', '1')], limit=1)
cliente_generico = env.ref('l10n_pe_pos.partner_pe_cf', raise_if_not_found=False) or \
    env['res.partner'].search([('name', '=', 'CLIENTES VARIOS'), ('vat', '=', '00000000')], limit=1) or \
    env['res.partner'].create({'name': 'CLIENTES VARIOS', 'vat': '00000000', 'country_id': env.ref('base.pe').id,
                               'l10n_latam_identification_type_id': dni.id})
pos = env['pos.config'].search([('company_id', '=', company.id), ('name', '=', 'Caja SUNAT')], limit=1) or \
    env['pos.config'].create({
        'name': 'Caja SUNAT', 'company_id': company.id, 'invoice_journal_id': j_fac.id,
        'payment_method_ids': [(6, 0, efectivo.ids)], 'l10n_pe_edi_boleta_journal_id': j_bol.id,
        'l10n_pe_edi_factura_journal_id': j_fac.id, 'l10n_pe_edi_default_partner_id': cliente_generico.id,
        'l10n_pe_edi_auto_send': True})
print("5. Punto de venta: %s | boletas %s | facturas %s | cliente genérico %s" % (
    pos.name, pos.l10n_pe_edi_boleta_journal_id.name, pos.l10n_pe_edi_factura_journal_id.name,
    pos.l10n_pe_edi_default_partner_id.name))
env.cr.commit()  # la configuración queda guardada aunque falle el envío de la factura de verificación

# 6) Factura de verificación (solo si todavía no hay una aceptada por SUNAT)
aceptada = env['account.move'].search([('journal_id', '=', j_fac.id), ('l10n_pe_edi_state', '=', 'accepted')],
                                      limit=1)
if aceptada:
    print("6. Ya hay una factura aceptada por SUNAT: %s" % aceptada.name)
else:
    ruc = env['l10n_latam.identification.type'].search([('l10n_pe_vat_code', '=', '6')], limit=1)
    cliente = env['res.partner'].search([('vat', '=', '20123456786')], limit=1) or env['res.partner'].create({
        'name': 'CLIENTE DEMO SUNAT S.A.C.', 'vat': '20123456786', 'is_company': True, 'street': 'JR. DEMO 456',
        'country_id': env.ref('base.pe').id, 'l10n_latam_identification_type_id': ruc.id})
    doc01 = env['l10n_latam.document.type'].search([('code', '=', '01'), ('country_id.code', '=', 'PE')], limit=1)
    factura = env['account.move'].create({
        'move_type': 'out_invoice', 'partner_id': cliente.id, 'journal_id': j_fac.id,
        'invoice_date': datetime.date.today(), 'l10n_latam_document_type_id': doc01.id,
        'invoice_line_ids': [(0, 0, {'product_id': producto.id, 'quantity': 1, 'price_unit': 50.0,
                                     'tax_ids': [(6, 0, igv.ids)]})]})
    factura.action_post()
    try:
        if ENVIAR_SUNAT:
            factura.action_l10n_pe_edi_generate_and_send()
            print("6. Factura %s | total %.2f | SUNAT: %s | CDR %s - %s" % (
                factura.name, factura.amount_total, factura.l10n_pe_edi_state, factura.l10n_pe_edi_cdr_code,
                factura.l10n_pe_edi_cdr_description))
        else:
            factura.action_l10n_pe_edi_generate_xml()
            print("6. Factura %s | XML firmado %s (envío omitido)" % (factura.name, factura.l10n_pe_edi_xml_filename))
    except Exception as e:  # noqa: BLE001  (sin Internet, SUNAT caída, etc.: la factura queda en Error)
        print("6. Factura %s | NO se pudo enviar: %s" % (factura.name, e))
        print("   Revisa la pestaña SUNAT de la factura y pulsa 'Generar y enviar a SUNAT' cuando se resuelva.")
    env.cr.commit()
print("\nLISTO. En Odoo cambia a la empresa '%s' con el selector de empresas." % company.name)
