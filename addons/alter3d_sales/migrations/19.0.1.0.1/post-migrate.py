def migrate(cr, version):
    """Align BL lines that are still editable with their order line (gross TTC unit price + discount).

    Locked, confirmed, invoiced and cancelled BLs are immutable history and are left untouched.
    """
    if not version:
        return
    cr.execute(
        """
        UPDATE alter3d_bon_livraison_line ln
           SET discount = COALESCE(sol.discount, 0.0),
               price_unit = CASE
                   WHEN COALESCE(sol.product_uom_qty, 0) > 0 AND COALESCE(sol.discount, 0.0) < 100
                   THEN ROUND(sol.price_total / (sol.product_uom_qty * (1 - COALESCE(sol.discount, 0.0) / 100.0)), 2)
                   ELSE sol.price_unit
               END,
               subtotal = CASE
                   WHEN COALESCE(sol.product_uom_qty, 0) > 0
                   THEN ROUND(sol.price_total * ln.quantity / sol.product_uom_qty, 2)
                   ELSE ln.subtotal
               END
          FROM alter3d_bon_livraison bl, sale_order_line sol
         WHERE ln.bl_id = bl.id
           AND ln.sale_line_id = sol.id
           AND bl.state IN ('draft', 'waiting_gates')
           AND bl.payment_gate_state = 'pending'
        """
    )
    cr.execute(
        """
        UPDATE alter3d_bon_livraison bl
           SET amount_total = sub.total
          FROM (
              SELECT bl_id, ROUND(SUM(subtotal)::numeric, 2) AS total
                FROM alter3d_bon_livraison_line
               GROUP BY bl_id
          ) sub
         WHERE sub.bl_id = bl.id
           AND bl.state IN ('draft', 'waiting_gates')
           AND bl.payment_gate_state = 'pending'
        """
    )
