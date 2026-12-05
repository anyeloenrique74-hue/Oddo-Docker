# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    _inherit = 'pos.order'

    l10n_pe_edi_state = fields.Selection(related='account_move.l10n_pe_edi_state', string="Estado SUNAT")
    l10n_pe_edi_error_message = fields.Text(related='account_move.l10n_pe_edi_error_message')
    l10n_pe_edi_qr_image = fields.Binary(related='account_move.l10n_pe_edi_qr_image')
    # Odoo 19: el ticket del POS pinta el QR a partir del texto (qrCodeSrc), igual que l10n_jo_edi_pos
    l10n_pe_edi_qr_data = fields.Char(related='account_move.l10n_pe_edi_qr_data')
    # Solo para comprobantes electrónicos peruanos. Un related a l10n_latam_document_number no
    # basta: l10n_latam lo rellena con el nombre de CUALQUIER factura (p. ej. INV/2026/00010 de
    # un POS de otra empresa) y el ticket imprimía un "Comprobante SUNAT" que no existe.
    l10n_pe_edi_document_number = fields.Char(
        string="Nº comprobante SUNAT", compute='_compute_l10n_pe_edi_document_number',
        compute_sudo=True)  # como un related: el cajero no necesita permisos sobre account.move

    @api.depends('account_move.l10n_latam_document_number', 'account_move.l10n_pe_edi_is_required')
    def _compute_l10n_pe_edi_document_number(self):
        for order in self:
            move = order.account_move
            order.l10n_pe_edi_document_number = (
                move.l10n_latam_document_number if move.l10n_pe_edi_is_required else False)

    # ------------------------------------------------------------------
    # Force a Boleta/Factura for every Peru order, not only invoiced ones
    # ------------------------------------------------------------------
    def _l10n_pe_edi_pos_is_applicable(self):
        self.ensure_one()
        return bool(
            self.company_id.account_fiscal_country_id.code == 'PE'
            and not self.account_move
            and (self.config_id.l10n_pe_edi_boleta_journal_id or self.config_id.l10n_pe_edi_factura_journal_id)
        )

    def _l10n_pe_edi_prepare_for_invoice(self):
        """Make sure the order has everything ``_generate_pos_order_invoice`` needs
        (a partner, and ``to_invoice=True``) so the native POS flow that already
        knows how to build an account.move runs for this order too — SUNAT requires
        a fiscal document (Boleta or Factura) for every sale, not only the ones a
        customer explicitly asked to be invoiced."""
        self.ensure_one()
        config = self.config_id
        if not self.partner_id:
            if not config.l10n_pe_edi_default_partner_id:
                raise UserError(self.env._(
                    "Configura un 'Cliente genérico para Boleta' en Punto de Venta > Configuración > "
                    "%s (sección Facturación Electrónica SUNAT), o selecciona un cliente en la venta."
                ) % config.name)
            self.partner_id = config.l10n_pe_edi_default_partner_id
        self.to_invoice = True

    def _process_saved_order(self, draft):
        if not draft and self.state != 'cancel' and self._l10n_pe_edi_pos_is_applicable():
            self._l10n_pe_edi_prepare_for_invoice()
        return super()._process_saved_order(draft)

    def _prepare_invoice_vals(self):
        vals = super()._prepare_invoice_vals()
        if self.company_id.account_fiscal_country_id.code == 'PE':
            config = self.config_id
            is_ruc = self.partner_id.l10n_latam_identification_type_id.l10n_pe_vat_code == '6'
            journal = config.l10n_pe_edi_factura_journal_id if is_ruc else config.l10n_pe_edi_boleta_journal_id
            if journal:
                vals['journal_id'] = journal.id
        return vals

    def _generate_pos_order_invoice(self):
        result = super()._generate_pos_order_invoice()
        for order in self:
            move = order.sudo().account_move  # el core también lee/crea la factura del POS con sudo()
            config = order.config_id
            if (move and move.l10n_pe_edi_is_required and config.l10n_pe_edi_auto_send
                    and move.l10n_pe_edi_state not in ('sent', 'accepted')):
                try:
                    # Igual que el core de Odoo 19, que crea y publica la factura del POS con
                    # sudo(): el cajero no necesita permisos de Contabilidad para que su venta
                    # quede declarada ante SUNAT.
                    move.action_l10n_pe_edi_generate_and_send()
                except Exception as e:  # noqa: BLE001 — never let a SUNAT hiccup break the checkout
                    _logger.warning(
                        "No se pudo enviar a SUNAT el comprobante de la orden POS %s: %s", order.name, e)
                    # Si el fallo ocurrió antes de que pe_edi_sunat registrara un estado (p. ej. falta
                    # configurar el certificado), la orden quedaría sin estado y sin botón de reintento.
                    if not move.l10n_pe_edi_state:
                        move.write({'l10n_pe_edi_state': 'error', 'l10n_pe_edi_error_message': str(e)})
                        self.env['pe.edi.log'].create_log(move, 'send', False, str(e))
        return result

    def action_l10n_pe_edi_retry_send(self):
        for order in self:
            if not order.account_move:
                raise UserError(self.env._("Esta orden todavía no tiene un comprobante generado."))
            order.account_move.sudo().action_l10n_pe_edi_generate_and_send()
        return True
