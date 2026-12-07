def migrate(cr, version):
    """Keep the live POST counters when the quota columns take their final names."""
    if not version:
        return
    for old, new in (('post_window_start', 'rate_window_start'), ('post_window_count', 'post_attempt_count')):
        cr.execute(
            """
            SELECT 1 FROM information_schema.columns
             WHERE table_name = 'alter3d_whatsapp_onboarding' AND column_name = %s
            """,
            (old,),
        )
        if not cr.fetchone():
            continue
        cr.execute(
            """
            SELECT 1 FROM information_schema.columns
             WHERE table_name = 'alter3d_whatsapp_onboarding' AND column_name = %s
            """,
            (new,),
        )
        if cr.fetchone():
            continue
        cr.execute('ALTER TABLE alter3d_whatsapp_onboarding RENAME COLUMN "%s" TO "%s"' % (old, new))
