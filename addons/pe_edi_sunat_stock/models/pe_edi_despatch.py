from odoo import api, fields, models


class PeEdiDespatch(models.Model):
    _inherit = 'pe.edi.despatch'

    picking_id = fields.Many2one(
        'stock.picking', string="Albarán de origen",
        domain="[('company_id', '=', company_id), ('picking_type_code', '=', 'outgoing')]",
        help="Albarán de salida que respalda el traslado. Al elegirlo se precargan el "
             "destinatario, la mercadería y el peso bruto total.")

    @api.onchange('picking_id')
    def _onchange_picking_id(self):
        picking = self.picking_id
        if not picking:
            return
        if picking.partner_id:
            self.partner_id = picking.partner_id
        moves = picking.move_ids.filtered(lambda m: m.state != 'cancel')
        lines = [fields.Command.clear()]
        weight = 0.0
        for move in moves:
            qty = move.quantity or move.product_uom_qty
            lines.append(fields.Command.create({
                'product_id': move.product_id.id,
                'name': move.product_id.display_name,
                'quantity': qty,
                'product_uom_id': move.product_uom.id,
            }))
            weight += (move.product_id.weight or 0.0) * qty
        self.line_ids = lines
        if weight:
            self.peso_bruto_total = weight
