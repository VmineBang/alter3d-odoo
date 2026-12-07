def migrate(cr, version):
    """Repair any pre-existing Alg?rie mojibake strings in shipping records."""
    if not version:
        return

    for table, col in (
        ('alter3d_courier_account', 'name'),
        ('alter3d_shipment', 'package_description'),
        ('alter3d_shipment', 'street_address'),
        ('alter3d_dz_wilaya', 'name'),
        ('alter3d_dz_commune', 'name'),
        ('alter3d_dz_commune', 'stop_desk_address'),
    ):
        cr.execute(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_name = %s AND column_name = %s
            LIMIT 1
            """,
            (table, col),
        )
        if not cr.fetchone():
            continue
        cr.execute(
            f"""
            UPDATE {table}
            SET {col} = REPLACE({col}, 'Alg?rie', 'Algérie')
            WHERE {col} LIKE '%%Alg?rie%%'
            """
        )
