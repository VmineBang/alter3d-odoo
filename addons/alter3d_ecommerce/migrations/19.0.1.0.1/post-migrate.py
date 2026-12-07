import re
import secrets

from odoo.addons.alter3d_ecommerce.models.launch_campaign import (
    DEFAULT_TERMS_EN,
    DEFAULT_TERMS_FR,
    SLOT_DISTRIBUTION,
)


_OLD_DRAFT_TAIL_FR = "Ce texte est un brouillon à valider par Alter 3D Print avant publication."
_OLD_DRAFT_TAIL_EN = "This text is a draft for Alter 3D Print to approve before publication."
_OLD_DRAFT_TAIL_FR_RE = re.compile(r"Ce texte est un brouillon à valider par [^.]+ avant publication\.")
_OLD_DRAFT_TAIL_EN_RE = re.compile(r"This text is a draft for [^.]+ to approve before publication\.")


def _migrate_draft_launch_campaigns(cr):
    """Upgrade 2026-11-28-draft campaigns to approved terms and refresh untouched draft slot batches."""
    cr.execute(
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_name = 'alter3d_launch_campaign'
        LIMIT 1
        """
    )
    if not cr.fetchone():
        return 0

    cr.execute(
        """
        SELECT id, company_id, terms_fr, terms_en
        FROM alter3d_launch_campaign
        WHERE terms_version = '2026-11-28-draft'
        """
    )
    rows = cr.fetchall()
    if not rows:
        return 0

    expected_sorted = tuple(sorted(SLOT_DISTRIBUTION))
    upgraded = 0
    for cid, company_id, terms_fr, terms_en in rows:
        cleaned_fr = _OLD_DRAFT_TAIL_FR_RE.sub('', terms_fr or '').strip() or DEFAULT_TERMS_FR
        cleaned_en = _OLD_DRAFT_TAIL_EN_RE.sub('', terms_en or '').strip() or DEFAULT_TERMS_EN
        cr.execute(
            """
            UPDATE alter3d_launch_campaign
            SET terms_version = '2026-11-29-approved',
                terms_fr = %s,
                terms_en = %s,
                write_date = NOW()
            WHERE id = %s
            """,
            (cleaned_fr, cleaned_en, cid),
        )
        upgraded += 1

        cr.execute(
            """
            SELECT DISTINCT batch_number
            FROM alter3d_launch_stock_slot
            WHERE campaign_id = %s
            ORDER BY batch_number
            """,
            (cid,),
        )
        for (batch_no,) in cr.fetchall():
            cr.execute(
                """
                SELECT COUNT(*)
                FROM alter3d_launch_stock_slot
                WHERE campaign_id = %s AND batch_number = %s AND entry_id IS NOT NULL
                """,
                (cid, batch_no),
            )
            if int(cr.fetchone()[0] or 0) > 0:
                continue

            cr.execute(
                """
                SELECT discount_pct, COUNT(*)
                FROM alter3d_launch_stock_slot
                WHERE campaign_id = %s AND batch_number = %s
                GROUP BY discount_pct
                ORDER BY discount_pct
                """,
                (cid, batch_no),
            )
            current_dist = tuple((int(pct), int(cnt)) for pct, cnt in cr.fetchall())
            if current_dist == expected_sorted:
                continue

            cr.execute(
                """
                DELETE FROM alter3d_launch_stock_slot
                WHERE campaign_id = %s AND batch_number = %s AND entry_id IS NULL
                """,
                (cid, batch_no),
            )
            pool = [pct for pct, count in SLOT_DISTRIBUTION for _i in range(count)]
            secrets.SystemRandom().shuffle(pool)
            for slot_no, pct in enumerate(pool, start=1):
                cr.execute(
                    """
                    INSERT INTO alter3d_launch_stock_slot
                        (campaign_id, company_id, batch_number, slot_no, discount_pct, create_date, write_date)
                    VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
                    """,
                    (cid, company_id, batch_no, slot_no, pct),
                )
    return upgraded


def migrate(cr, version):
    if not version:
        return
    _migrate_draft_launch_campaigns(cr)
