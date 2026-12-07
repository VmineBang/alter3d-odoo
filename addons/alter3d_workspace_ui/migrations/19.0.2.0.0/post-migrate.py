def migrate(cr, version):
    """Promote pre-pilot default light dashboards to Batch 1 Matte React Bits once on 19.0.2.0.0 upgrade.

    Existing saved widget rows (width_mode, height_mode, sequence, is_visible) remain untouched,
    and users remain free to switch back to CoreUI Cobalt Light at any time via preferences.
    """
    if not version:
        return
    cr.execute(
        """
        UPDATE alter3d_user_dashboard
        SET theme_preview = 'react_bits_matte'
        WHERE theme_preview IN ('vision_cornell_light', 'coreui_cobalt_light')
        """
    )
