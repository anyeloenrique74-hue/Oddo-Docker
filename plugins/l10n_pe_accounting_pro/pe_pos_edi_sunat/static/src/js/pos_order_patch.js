/** @odoo-module **/
// Odoo 19: el ticket (OrderReceipt) ya no recibe un diccionario armado con
// export_for_printing(); recibe directamente el registro PosOrder
// (props.order). Los campos l10n_pe_edi_* de pos.order llegan solos al
// navegador porque pos.order carga todos sus campos, y se refrescan con la
// respuesta de sync_from_ui una vez que el servidor generó y envió el
// comprobante. Aquí solo se agrega el helper para pintar el QR, igual que
// hace la localización oficial l10n_jo_edi_pos de Odoo 19.
import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { qrCodeSrc } from "@point_of_sale/utils";

patch(PosOrder.prototype, {
    l10nPeEdiQrSrc() {
        return this.l10n_pe_edi_qr_data ? qrCodeSrc(this.l10n_pe_edi_qr_data) : "";
    },
});
