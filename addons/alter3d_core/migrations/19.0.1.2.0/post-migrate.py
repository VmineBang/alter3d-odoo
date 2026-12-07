def migrate(cr, version):
    """Flag the existing candle workshop once; from now on the flag, not the company name, decides."""
    if not version:
        return
    cr.execute(
        """
        UPDATE res_company
           SET alter3d_is_candle_company = TRUE
         WHERE alter3d_is_candle_company IS NOT TRUE
           AND (
               id IN (
                   SELECT res_id FROM ir_model_data
                    WHERE module = 'alter3d_core' AND name = 'company_alter_candle_synthetic'
                      AND model = 'res.company'
               )
               OR name ILIKE '%%layl%%'
               OR name ILIKE '%%candle%%'
           )
        """
    )
