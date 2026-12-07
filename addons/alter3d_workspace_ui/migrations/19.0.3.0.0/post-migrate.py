def _column_exists(cr, table_name, column_name):
    cr.execute(
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_name = %s AND column_name = %s
        LIMIT 1
        """,
        (table_name, column_name),
    )
    return bool(cr.fetchone())


def migrate(cr, version):
    """Migrate 19.0.2.0.0 workspace themes to 3-mode ('dark'|'light'|'mix') & remove duplicate lower fleet widget.

    Preserves all saved user widget IDs, widths, heights, sequence order, visibility, and role defaults.
    """
    if not version:
        return

    dark_legacy = (
        'react_bits_matte',
        'vision_cornell_dark',
        'option_1_linear_atelier',
        'option_4_swiss_telemetry',
    )
    light_legacy = (
        'coreui_cobalt_light',
        'vision_cornell_light',
        'option_2_mercury_executive',
        'option_3_claude_editorial',
    )

    has_ui_mode = _column_exists(cr, 'alter3d_user_dashboard', 'ui_theme_mode')
    has_theme_preview = _column_exists(cr, 'alter3d_user_dashboard', 'theme_preview')

    if has_ui_mode and has_theme_preview:
        cr.execute(
            """
            UPDATE alter3d_user_dashboard
            SET ui_theme_mode = CASE
                WHEN ui_theme_mode IN ('dark', 'light', 'mix') THEN ui_theme_mode
                WHEN theme_preview IN ('dark', 'light', 'mix') THEN theme_preview
                WHEN theme_preview IN %s THEN 'light'
                WHEN theme_preview IN %s THEN 'dark'
                ELSE 'dark'
            END
            """,
            (light_legacy, dark_legacy),
        )
        cr.execute(
            """
            UPDATE alter3d_user_dashboard
            SET theme_preview = ui_theme_mode
            WHERE theme_preview IS NULL OR theme_preview NOT IN ('dark', 'light', 'mix')
            """
        )
    elif has_theme_preview:
        cr.execute(
            """
            UPDATE alter3d_user_dashboard
            SET theme_preview = 'dark'
            WHERE theme_preview IN %s
            """,
            (dark_legacy,),
        )
        cr.execute(
            """
            UPDATE alter3d_user_dashboard
            SET theme_preview = 'light'
            WHERE theme_preview IN %s
            """,
            (light_legacy,),
        )

    if _column_exists(cr, 'alter3d_role_workspace_profile', 'recommended_theme'):
        cr.execute(
            """
            UPDATE alter3d_role_workspace_profile
            SET recommended_theme = 'dark'
            WHERE recommended_theme IN %s
            """,
            (dark_legacy,),
        )
        cr.execute(
            """
            UPDATE alter3d_role_workspace_profile
            SET recommended_theme = 'light'
            WHERE recommended_theme IN %s
            """,
            (light_legacy,),
        )

    # Remove legacy duplicate lower fleet widget while preserving all other saved widget IDs/layout settings
    if _column_exists(cr, 'alter3d_dashboard_widget', 'widget_key'):
        cr.execute(
            """
            DELETE FROM alter3d_dashboard_widget
            WHERE widget_key = 'ops_fleet_spools'
            """
        )
