{
    'name': "Perú - Guía de Remisión SUNAT ↔ Inventario (puente)",
    'summary': "Módulo puente: vincula la Guía de Remisión Electrónica (pe_edi_sunat) con el "
               "albarán de Inventario (stock) y precarga destinatario, mercadería y peso.",
    'description': """
Módulo puente (bridge) entre dos plugins independientes:

* ``pe_edi_sunat``: Facturación Electrónica SUNAT, que incluye la Guía de Remisión Electrónica (GRE).
* ``stock``: Inventario de Odoo.

En el addon original (Odoo 18) el modelo ``pe.edi.despatch`` declaraba un campo ``picking_id`` hacia
``stock.picking`` sin que ``stock`` figurara en ``depends``. Funcionaba solo si Inventario ya estaba
instalado; en una base sin Inventario el registro de modelos de Odoo no carga
(``Field pe.edi.despatch.picking_id with unknown comodel_name 'stock.picking'``).

La solución de la arquitectura de plugins de Odoo es la de los módulos ``sale_stock``,
``purchase_stock``, etc.: un módulo puente con ``auto_install: True`` que Odoo instala solo
cuando ya están instaladas **todas** sus dependencias. Así ``pe_edi_sunat`` queda liviano y la
integración con Inventario aparece sola el día que se instala Inventario.

Al elegir el albarán en la guía se precargan el destinatario, las líneas de mercadería
(producto, descripción, cantidad, unidad) y el peso bruto total (peso del producto × cantidad).
    """,
    'version': '19.0.1.0.0',
    'category': 'Accounting/Localizations',
    'author': "Proyecto Oddo-Docker (UNAS - FIIS)",
    'license': 'LGPL-3',
    'depends': ['pe_edi_sunat', 'stock'],
    'data': [
        'views/pe_edi_despatch_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': True,
}
