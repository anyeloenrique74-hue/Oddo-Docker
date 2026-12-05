"""Prueba de punta a punta de los plugins de Facturación Electrónica SUNAT sobre Odoo 19.

Se ejecuta con ``odoo shell`` (que expone la variable ``env``) sobre una base de PRUEBA:

    docker compose run --rm odoo odoo -d prueba_sunat \
        -i pe_edi_sunat,l10n_pe_accounting_pro,pe_pos_edi_sunat --stop-after-init
    docker compose run --rm -T odoo odoo shell -d prueba_sunat --no-http < tests/prueba_e2e_sunat.py

Sin conexión a SUNAT Beta (solo genera y firma, no envía):

    docker compose run --rm -T -e ENVIAR_SUNAT=0 odoo odoo shell -d prueba_sunat --no-http < tests/prueba_e2e_sunat.py

Al terminar puedes borrar la base:  docker compose exec db dropdb -U odoo prueba_sunat

Qué verifica:
  1. Empresa peruana con plan contable PCGE, certificado digital y credenciales SOL de Beta (MODDATOS).
  2. Numeración SUNAT SERIE-CORRELATIVO (F001-00000001) y restricción de serie de 4 caracteres.
  3. XML UBL 2.1 firmado (XMLDSig RSA-SHA256), con la firma verificada de forma independiente.
  4. QR, representación impresa (RIDE) y línea del Registro de Ventas (PLE de l10n_pe_accounting_pro).
  5. Envío a SUNAT Beta y CDR de aceptación (Factura y Boleta).
  6. POS: un cajero SIN permisos contables vende; se emite Boleta o Factura según el cliente, se envía
     a SUNAT al cobrar y el ticket recibe número, estado y QR. El cajero no puede leer la Clave SOL.
     Una venta que no es comprobante SUNAT no imprime "Comprobante SUNAT" en el ticket.
"""
import base64
import copy
import datetime
import hashlib
import os
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from lxml import etree

from odoo import fields

ENVIAR_SUNAT = os.environ.get('ENVIAR_SUNAT', '1') != '0'
RESULTADOS = {'ok': 0}


def check(condicion, mensaje, detalle=''):
    if not condicion:
        print("  [FALLA] %s %s" % (mensaje, detalle))
        raise SystemExit(1)
    RESULTADOS['ok'] += 1
    print("  [OK] %s" % mensaje)


def verificar_firma(xml_bytes):
    """Verifica la firma enveloped sin usar el código del módulo: SignatureValue sobre
    SignedInfo (C14N inclusivo) y DigestValue = sha256(C14N del documento sin la firma)."""
    ds = "http://www.w3.org/2000/09/xmldsig#"
    root = etree.fromstring(xml_bytes)
    firma = root.find('.//{%s}Signature' % ds)
    digest = firma.find('.//{%s}DigestValue' % ds).text
    valor = base64.b64decode(firma.find('{%s}SignatureValue' % ds).text)
    der = base64.b64decode(firma.find('.//{%s}X509Certificate' % ds).text)
    clave_publica = x509.load_der_x509_certificate(der).public_key()
    signed_info = etree.tostring(firma.find('{%s}SignedInfo' % ds), method='c14n', exclusive=False)
    clave_publica.verify(valor, signed_info, padding.PKCS1v15(), hashes.SHA256())
    sin_firma = copy.deepcopy(root)
    nodo = sin_firma.find('.//{%s}Signature' % ds)
    nodo.getparent().remove(nodo)
    calculado = base64.b64encode(hashlib.sha256(
        etree.tostring(sin_firma, method='c14n', exclusive=False)).digest()).decode()
    return calculado == digest


admin = env.ref('base.user_admin')

print("== 1. Empresa peruana, certificado y credenciales de Beta ==")
company = env['res.company'].search([('vat', '=', '20000000001')], limit=1)
if not company:
    company = env['res.company'].create({
        'name': 'EMPRESA DEMO S.A.C.', 'vat': '20000000001', 'street': 'AV. DEMO 123',
        'country_id': env.ref('base.pe').id, 'currency_id': env.ref('base.PEN').id})
    env['account.chart.template'].try_loading('pe', company=company, install_demo=False)
admin.write({'company_ids': [(4, company.id)], 'company_id': company.id})
env = env(user=admin, context=dict(env.context, allowed_company_ids=[company.id]))
company = env['res.company'].browse(company.id)
check(company.account_fiscal_country_id.code == 'PE' and company.chart_template == 'pe',
      "compañía %s con país fiscal PE y plan PCGE" % company.name)
check(admin.has_group('pe_edi_sunat.group_pe_edi_manager'),
      "el administrador quedó como Administrador de Facturación Electrónica al instalar")

if not company.l10n_pe_edi_certificate_id:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'EMPRESA DEMO S.A.C. - PRUEBAS')])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    crt = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(key.public_key())
           .serial_number(x509.random_serial_number()).not_valid_before(ahora - datetime.timedelta(days=1))
           .not_valid_after(ahora + datetime.timedelta(days=365)).sign(key, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(b'demo', key, crt, None,
                                                serialization.BestAvailableEncryption(b'demo123'))
    cert = env['pe.edi.certificate'].create({
        'name': 'Certificado de pruebas', 'company_id': company.id, 'pfx_file': base64.b64encode(pfx),
        'pfx_filename': 'pruebas.pfx', 'password': 'demo123', 'is_test': True})
    cert.action_validate()
    company.write({'l10n_pe_edi_certificate_id': cert.id, 'l10n_pe_edi_environment': 'beta',
                   'l10n_pe_edi_sol_user': 'MODDATOS', 'l10n_pe_edi_sol_password': 'moddatos'})
check(company.l10n_pe_edi_certificate_id.state == 'valid', "certificado digital validado",
      company.l10n_pe_edi_certificate_id.error_message or '')

print("== 2. Diarios con serie SUNAT, clientes y producto ==")
Journal = env['account.journal']


def diario(code, name, jtype, **vals):
    return Journal.search([('company_id', '=', company.id), ('code', '=', code)], limit=1) or Journal.create(
        dict(name=name, code=code, type=jtype, company_id=company.id, **vals))


j_fac = diario('F001', 'Facturas F001', 'sale', l10n_latam_use_documents=True, l10n_pe_edi_series='F001')
j_bol = diario('B001', 'Boletas B001', 'sale', l10n_latam_use_documents=True, l10n_pe_edi_series='B001')
try:
    with env.cr.savepoint():
        j_bol.l10n_pe_edi_series = 'B1'
        j_bol.flush_recordset()
    check(False, "la serie SUNAT de 2 caracteres debía rechazarse")
except Exception as e:  # noqa: BLE001
    check('4 caracteres' in str(e), "la serie SUNAT exige 4 caracteres alfanuméricos")

tipo_ruc = env['l10n_latam.identification.type'].search([('l10n_pe_vat_code', '=', '6')], limit=1)
tipo_dni = env['l10n_latam.identification.type'].search([('l10n_pe_vat_code', '=', '1')], limit=1)
Partner = env['res.partner']
cliente_ruc = Partner.search([('vat', '=', '20123456786')], limit=1) or Partner.create({
    'name': 'CLIENTE CORPORATIVO DEMO S.A.C.', 'vat': '20123456786', 'is_company': True,
    'street': 'JR. CLIENTE 456', 'country_id': env.ref('base.pe').id,
    'l10n_latam_identification_type_id': tipo_ruc.id})
cliente_dni = Partner.search([('vat', '=', '12345678')], limit=1) or Partner.create({
    'name': 'CLIENTE PERSONA DEMO', 'vat': '12345678', 'country_id': env.ref('base.pe').id,
    'l10n_latam_identification_type_id': tipo_dni.id})
igv = env['account.tax'].search([('company_id', '=', company.id), ('type_tax_use', '=', 'sale'),
                                 ('l10n_pe_edi_tax_code', '=', '1000'), ('amount', '=', 18)], limit=1)
check(bool(igv), "IGV 18%% de la localización: %s" % igv.name)
producto = env['product.product'].search([('default_code', '=', 'PRUEBA-SUNAT')], limit=1) or \
    env['product.product'].create({'name': 'Producto de prueba', 'default_code': 'PRUEBA-SUNAT',
                                   'list_price': 100.0, 'type': 'consu', 'available_in_pos': True,
                                   'taxes_id': [(6, 0, igv.ids)]})


def emitir(cliente, diario_venta, codigo_doc):
    doc = env['l10n_latam.document.type'].search([('code', '=', codigo_doc), ('country_id.code', '=', 'PE')], limit=1)
    move = env['account.move'].create({
        'move_type': 'out_invoice', 'partner_id': cliente.id, 'journal_id': diario_venta.id,
        'invoice_date': fields.Date.context_today(admin), 'l10n_latam_document_type_id': doc.id,
        'invoice_line_ids': [(0, 0, {'product_id': producto.id, 'quantity': 2, 'price_unit': 100.0,
                                     'tax_ids': [(6, 0, igv.ids)]})]})
    move.action_post()
    move.action_l10n_pe_edi_generate_xml()
    return move


print("== 3. Factura electrónica (01) ==")
factura = emitir(cliente_ruc, j_fac, '01')
print("  %s | total %.2f | %s" % (factura.l10n_latam_document_number, factura.amount_total,
                                  factura.l10n_pe_edi_xml_filename))
check(factura.l10n_latam_document_number.startswith('F001-'), "numeración SUNAT SERIE-CORRELATIVO")
check(verificar_firma(base64.b64decode(factura.l10n_pe_edi_xml_file)),
      "XML UBL 2.1 firmado; firma XMLDSig RSA-SHA256 verificada de forma independiente")
check(bool(factura.l10n_pe_edi_qr_image), "código QR generado")
ple = env['l10n_pe_accounting.ple.sale.line'].search([('move_id', '=', factura.id)])
check(bool(ple), "l10n_pe_accounting_pro registró la factura en el Registro de Ventas (PLE)")
html = env['ir.actions.report']._render_qweb_html('account.report_invoice', factura.ids)[0].decode()
check('FACTURA ELECTR' in html and 'Hash' in html, "representación impresa (RIDE) con leyenda SUNAT y hash")

print("== 4. Boleta electrónica (03) ==")
boleta = emitir(cliente_dni, j_bol, '03')
check(boleta.l10n_latam_document_number.startswith('B001-')
      and verificar_firma(base64.b64decode(boleta.l10n_pe_edi_xml_file)),
      "boleta %s firmada" % boleta.l10n_latam_document_number)

print("== 5. Un usuario con solo el grupo estándar 'Facturación' publica y abre facturas ==")
facturador = env['res.users'].search([('login', '=', 'facturador_prueba')], limit=1) or \
    env['res.users'].with_context(no_reset_password=True).create({
        'name': 'Facturador de prueba', 'login': 'facturador_prueba', 'company_id': company.id,
        'company_ids': [(6, 0, company.ids)], 'group_ids': [(6, 0, [env.ref('account.group_account_invoice').id])]})
fenv = env(user=facturador)
doc01 = fenv['l10n_latam.document.type'].search([('code', '=', '01'), ('country_id.code', '=', 'PE')], limit=1)
borrador = fenv['account.move'].create({
    'move_type': 'out_invoice', 'partner_id': cliente_ruc.id, 'journal_id': j_fac.id,
    'l10n_latam_document_type_id': doc01.id,
    'invoice_line_ids': [(0, 0, {'product_id': producto.id, 'quantity': 1, 'price_unit': 10.0,
                                 'tax_ids': [(6, 0, igv.ids)]})]})
borrador.action_post()
check(borrador.state == 'posted', "el facturador publicó %s" % borrador.name)
campos_formulario = fenv['account.move'].get_views([(False, 'form')])['models']['account.move']['fields']
borrador.web_read({nombre: {} for nombre in campos_formulario})
check(True, "el facturador abre el formulario de la factura (sin AccessError)")
check(bool(env['l10n_pe_accounting.ple.sale.line'].search([('move_id', '=', borrador.id)])),
      "la factura del facturador también llegó al Registro de Ventas (PLE)")

if ENVIAR_SUNAT:
    print("== 6. Envío a SUNAT Beta (%s) ==" % company.l10n_pe_edi_get_bill_service_url())
    for comprobante in factura | boleta:
        comprobante.action_l10n_pe_edi_send()
        check(comprobante.l10n_pe_edi_state == 'accepted',
              "CDR %s: %s" % (comprobante.l10n_pe_edi_cdr_code, comprobante.l10n_pe_edi_cdr_description),
              comprobante.l10n_pe_edi_error_message or '')

    # Boleta con todos los tipos de afectación habituales de una venta al público: gravada (IGV),
    # exonerada (9997), inafecta (9998) y un producto SIN impuesto configurado (se declara inafecto).
    impuesto = lambda codigo: env['account.tax'].search([  # noqa: E731
        ('company_id', '=', company.id), ('type_tax_use', '=', 'sale'), ('l10n_pe_edi_tax_code', '=', codigo)], limit=1)
    doc03 = env['l10n_latam.document.type'].search([('code', '=', '03'), ('country_id.code', '=', 'PE')], limit=1)
    mixta = env['account.move'].create({
        'move_type': 'out_invoice', 'partner_id': cliente_dni.id, 'journal_id': j_bol.id,
        'invoice_date': fields.Date.context_today(admin), 'l10n_latam_document_type_id': doc03.id,
        'invoice_line_ids': [(0, 0, {'product_id': producto.id, 'quantity': 1, 'price_unit': precio,
                                     'tax_ids': [(6, 0, impuestos.ids)]})
                             for precio, impuestos in ((100.0, igv), (50.0, impuesto('9997')),
                                                       (30.0, impuesto('9998')), (20.0, env['account.tax']))]})
    mixta.action_post()
    mixta.action_l10n_pe_edi_generate_xml()
    mixta.action_l10n_pe_edi_send()
    check(mixta.l10n_pe_edi_state == 'accepted',
          "boleta gravada + exonerada + inafecta + sin impuesto: CDR %s: %s" % (
              mixta.l10n_pe_edi_cdr_code, mixta.l10n_pe_edi_cdr_description), mixta.l10n_pe_edi_error_message or '')

    # Un comprobante que quedó en Error se corrige y se reenvía con "Generar y enviar a SUNAT": debe
    # armarse un XML nuevo con los datos actuales, no reenviar el XML anterior.
    reintento = emitir(cliente_dni, j_bol, '03')
    reintento.write({'l10n_pe_edi_state': 'error',
                     'l10n_pe_edi_xml_file': base64.b64encode(b'<xml-anterior-invalido/>')})
    reintento.action_l10n_pe_edi_generate_and_send()
    check(reintento.l10n_pe_edi_state == 'accepted',
          "tras un Error, 'Generar y enviar' regenera el XML y SUNAT lo acepta: %s" %
          reintento.l10n_pe_edi_cdr_description, reintento.l10n_pe_edi_error_message or '')
else:
    print("== 6. Envío a SUNAT omitido (ENVIAR_SUNAT=0) ==")

print("== 7. Punto de Venta: el cajero vende y SUNAT recibe el comprobante ==")
caja_journal = diario('CSH1', 'Efectivo', 'cash')
efectivo = env['pos.payment.method'].search([('journal_id', '=', caja_journal.id)], limit=1) or \
    env['pos.payment.method'].create({'name': 'Efectivo', 'journal_id': caja_journal.id, 'company_id': company.id})
varios = Partner.search([('name', '=', 'CLIENTES VARIOS'), ('vat', '=', '00000000')], limit=1) or Partner.create({
    'name': 'CLIENTES VARIOS', 'vat': '00000000', 'country_id': env.ref('base.pe').id,
    'l10n_latam_identification_type_id': tipo_dni.id})
pos = env['pos.config'].search([('company_id', '=', company.id), ('name', '=', 'Caja Prueba')], limit=1) or \
    env['pos.config'].create({
        'name': 'Caja Prueba', 'company_id': company.id, 'invoice_journal_id': j_fac.id,
        'payment_method_ids': [(6, 0, efectivo.ids)], 'l10n_pe_edi_boleta_journal_id': j_bol.id,
        'l10n_pe_edi_factura_journal_id': j_fac.id, 'l10n_pe_edi_default_partner_id': varios.id,
        'l10n_pe_edi_auto_send': ENVIAR_SUNAT})
if not pos.current_session_id:
    pos.open_ui()
    pos.current_session_id.set_opening_control(0, None)
sesion = pos.current_session_id

cajero = env['res.users'].search([('login', '=', 'cajero_prueba')], limit=1) or \
    env['res.users'].with_context(no_reset_password=True).create({
        'name': 'Cajero de prueba', 'login': 'cajero_prueba', 'company_id': company.id,
        'company_ids': [(6, 0, company.ids)],
        'group_ids': [(6, 0, [env.ref('base.group_user').id, env.ref('point_of_sale.group_pos_user').id])]})
check(not cajero.has_group('pe_edi_sunat.group_pe_edi_user') and not cajero.has_group('account.group_account_invoice'),
      "el cajero no tiene permisos de Facturación Electrónica ni de Contabilidad")
try:
    env(user=cajero)['res.company'].browse(company.id).l10n_pe_edi_sol_password
    check(False, "el cajero no debería poder leer la Clave SOL")
except Exception as e:  # noqa: BLE001
    check(type(e).__name__ == 'AccessError', "el cajero NO puede leer la Clave SOL")


def pedido_pos(cliente):
    totales = igv.compute_all(10.0, company.currency_id, 2)
    ref = str(uuid.uuid4())
    return {
        'uuid': ref, 'name': 'Order %s' % ref, 'session_id': sesion.id, 'user_id': cajero.id,
        'partner_id': cliente and cliente.id, 'pricelist_id': pos.pricelist_id.id, 'fiscal_position_id': False,
        'date_order': fields.Datetime.to_string(fields.Datetime.now()), 'last_order_preparation_change': '{}',
        'amount_total': totales['total_included'], 'amount_paid': totales['total_included'], 'amount_return': 0,
        'amount_tax': totales['total_included'] - totales['total_excluded'], 'to_invoice': False, 'state': 'paid',
        'lines': [(0, 0, {'product_id': producto.id, 'qty': 2, 'price_unit': 10.0, 'pack_lot_ids': [],
                          'price_subtotal': totales['total_excluded'], 'price_subtotal_incl': totales['total_included'],
                          'tax_ids': [(6, 0, igv.ids)]})],
        'payment_ids': [(0, 0, {'amount': totales['total_included'], 'name': fields.Datetime.now(),
                                'payment_method_id': efectivo.id})],
    }


for etiqueta, cliente, serie, codigo in (("venta sin cliente", False, 'B001', '03'),
                                         ("venta a cliente con RUC", cliente_ruc, 'F001', '01')):
    datos = env(user=cajero)['pos.order'].sync_from_ui([pedido_pos(cliente)])['pos.order'][0]
    orden = env['pos.order'].browse(datos['id'])
    comprobante = orden.account_move
    check(comprobante.l10n_latam_document_number.startswith(serie) and comprobante.l10n_latam_document_type_id.code == codigo,
          "%s -> %s %s (tipo %s)" % (etiqueta, 'Boleta' if codigo == '03' else 'Factura',
                                     comprobante.l10n_latam_document_number, codigo))
    if ENVIAR_SUNAT:
        check(comprobante.l10n_pe_edi_state == 'accepted', "enviado al cobrar y aceptado: %s" %
              comprobante.l10n_pe_edi_cdr_description, comprobante.l10n_pe_edi_error_message or '')
    check(datos.get('l10n_pe_edi_document_number') == comprobante.l10n_latam_document_number,
          "el POS recibe el número SUNAT para imprimirlo en el ticket")
    check(bool(env['l10n_pe_accounting.ple.sale.line'].search([('move_id', '=', comprobante.id)])),
          "la venta del POS quedó en el Registro de Ventas (PLE)")

# Una factura que NO es comprobante SUNAT (diario sin documentos; equivale al POS de una empresa
# de otro país) no debe imprimir "Comprobante SUNAT" en el ticket, aunque l10n_latam le asigne
# un número de documento (su nombre, p. ej. INV/2026/00010).
j_interno = diario('NOFE', 'Ventas sin comprobante SUNAT', 'sale', l10n_latam_use_documents=False)
interna = env['account.move'].create({
    'move_type': 'out_invoice', 'partner_id': cliente_ruc.id, 'journal_id': j_interno.id,
    'invoice_line_ids': [(0, 0, {'product_id': producto.id, 'quantity': 1, 'price_unit': 10.0})]})
interna.action_post()
check(interna.l10n_latam_document_number and not interna.l10n_pe_edi_is_required
      and not env['pos.order'].new({'account_move': interna.id}).l10n_pe_edi_document_number,
      "una venta que no es comprobante SUNAT (%s) no imprime 'Comprobante SUNAT'" % interna.name)

env.cr.commit()
print("\nRESULTADO: %d verificaciones OK" % RESULTADOS['ok'])
