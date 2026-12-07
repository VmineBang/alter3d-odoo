from odoo.tools import SQL

# SEC-N4: stop-desk hubs typed by hand in dz_wilayas_data.xml used spellings that differ from the
# canonical 1,541-commune list, so every database carried four duplicate communes (1,545 rows).
RENAMED_STOP_DESK_COMMUNES = (
    ('dz_commune_15_tizi_ouzou', 'Tizi-Ouzou'),
    ('dz_commune_16_cheraga', 'Cheraga'),
    ('dz_commune_19_setif', 'Setif'),
    ('dz_commune_31_oran', 'Es Senia'),
)


def migrate(cr, version):
    """Keep the XML-owned stop-desk row, repoint every reference to it, drop the seeded duplicate."""
    if not version:
        return

    cr.execute(
        """
        SELECT cl.relname, a.attname
          FROM pg_constraint c
          JOIN pg_class cl ON cl.oid = c.conrelid
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
         WHERE c.confrelid = 'alter3d_dz_commune'::regclass
           AND c.contype = 'f'
        """
    )
    fk_columns = cr.fetchall()

    for xml_name, canonical_name in RENAMED_STOP_DESK_COMMUNES:
        cr.execute(
            """
            SELECT res_id FROM ir_model_data
             WHERE module = 'alter3d_shipping' AND model = 'alter3d.dz.commune' AND name = %s
            """,
            (xml_name,),
        )
        row = cr.fetchone()
        if not row:
            continue
        keep_id = row[0]
        cr.execute('SELECT wilaya_id FROM alter3d_dz_commune WHERE id = %s', (keep_id,))
        wilaya_row = cr.fetchone()
        if not wilaya_row:
            continue
        cr.execute(
            'SELECT id FROM alter3d_dz_commune WHERE wilaya_id = %s AND name = %s AND id <> %s',
            (wilaya_row[0], canonical_name, keep_id),
        )
        duplicate = cr.fetchone()
        if duplicate:
            for table, column in fk_columns:
                cr.execute(SQL(
                    'UPDATE %s SET %s = %s WHERE %s = %s',
                    SQL.identifier(table), SQL.identifier(column), keep_id,
                    SQL.identifier(column), duplicate[0],
                ))
            cr.execute('DELETE FROM alter3d_dz_commune WHERE id = %s', (duplicate[0],))
        cr.execute('UPDATE alter3d_dz_commune SET name = %s WHERE id = %s', (canonical_name, keep_id))
