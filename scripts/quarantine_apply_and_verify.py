# Executed inside `odoo shell --no-http` against the restored quarantine copy only
# (scripts/restore-quarantine.sh). Applies post-restore quarantine across all companies
# (including archived), then enforces hard 0-live assertions across all outbound channels.
import hashlib
import os
import sys

problems = []

Backup = env['alter3d.backup.run']
for company in env['res.company'].sudo().with_context(active_test=False).search([], order='id asc'):
    applied = Backup.action_apply_company_post_restore_quarantine(company)
    print(
        f"QUARANTINE_APPLIED company_id={company.id} "
        f"wa_sessions={applied['quarantined_wa_sessions']} "
        f"live_couriers_demoted={applied['demoted_live_couriers']} "
        f"ai_providers_demoted={applied['demoted_ai_providers']} "
        f"voice_engines_demoted={applied['demoted_voice_engines']} "
        f"social_accounts_demoted={applied['demoted_social_accounts']} "
        f"cod_funnels_demoted={applied['demoted_cod_funnels']} "
        f"pixel_outbox_quarantined={applied['quarantined_pixel_outbox']}"
    )
if 'fetchmail.server' in env:
    active_fetchmail = env['fetchmail.server'].sudo().search([('active', '=', True)])
    if active_fetchmail:
        active_fetchmail.write({'active': False})
env.cr.commit()

if not env['ir.config_parameter'].sudo().get_param('database.is_neutralized'):
    problems.append('database.is_neutralized is not set (odoo neutralize did not run)')

env.cr.execute("""
    SELECT count(*) FROM ir_cron c
     WHERE c.active AND c.id NOT IN (
           SELECT res_id FROM ir_model_data
            WHERE module = 'base' AND name = 'autovacuum_job' AND model = 'ir.cron')
""")
active_crons = env.cr.fetchone()[0]
print(f'ACTIVE_SCHEDULED_ACTIONS_EXCEPT_AUTOVACUUM={active_crons}')
if active_crons:
    problems.append(f'{active_crons} scheduled action(s) still active')

servers = env['ir.mail_server'].sudo().search([('active', '=', True)])
real_servers = servers.filtered(lambda s: (s.smtp_host or '') != 'invalid')
print(f'ACTIVE_MAIL_SERVERS={len(servers)} NON_NEUTRALIZED={len(real_servers)}')
if real_servers:
    problems.append(f'{len(real_servers)} outgoing mail server(s) not neutralized')

if 'fetchmail.server' in env:
    fetchmail_active = env['fetchmail.server'].sudo().search_count([('active', '=', True)])
    print(f'ACTIVE_FETCHMAIL_SERVERS={fetchmail_active}')
    if fetchmail_active:
        problems.append(f'{fetchmail_active} fetchmail server(s) still active')

if 'alter3d.whatsapp.session' in env:
    Session = env['alter3d.whatsapp.session'].sudo()
    unlocked = Session.search_count([('active', '=', True), ('session_state', '!=', 'quarantined_post_restore')])
    live_wa = Session.with_context(active_test=False).search_count([
        '|', ('transport_mode', '=', 'live'), ('live_authorized', '=', True),
    ])
    print(f'WHATSAPP_ACTIVE_NOT_QUARANTINED={unlocked} WHATSAPP_LIVE_OR_AUTHORIZED={live_wa}')
    if unlocked:
        problems.append(f'{unlocked} WhatsApp session(s) not quarantined')
    if live_wa:
        problems.append(f'{live_wa} WhatsApp session(s) still live or authorized')

for label, model_name, mode_field, auth_field in (
    ('COURIERS_LIVE_OR_AUTHORIZED', 'alter3d.courier.account', 'transport_mode', 'live_authorized'),
    ('AI_PROVIDERS_LIVE_OR_AUTHORIZED', 'alter3d.ai.provider', 'transport_mode', 'live_authorized'),
    ('VOICE_ENGINES_LIVE_OR_AUTHORIZED', 'alter3d.ai.voice.engine', 'transport_mode', 'live_authorized'),
    ('SOCIAL_ACCOUNTS_LIVE_OR_AUTHORIZED', 'alter3d.social.account', 'transport_mode', 'live_authorized'),
    ('COD_FUNNELS_LIVE_OR_AUTHORIZED', 'alter3d.cod.funnel', 'pixel_transport_mode', 'live_pixel_authorized'),
):
    if model_name in env:
        Model = env[model_name].sudo().with_context(active_test=False)
        still_live = Model.search_count(['|', (mode_field, '=', 'live'), (auth_field, '=', True)])
        print(f'{label}={still_live}')
        if still_live:
            problems.append(f'{still_live} {model_name} record(s) still live or authorized')

if 'alter3d.pixel.event.outbox' in env:
    Outbox = env['alter3d.pixel.event.outbox'].sudo().with_context(active_test=False)
    live_or_pending_px = Outbox.search_count(['|', ('transport_mode', '=', 'live'), ('state', '=', 'queued')])
    print(f'PIXEL_OUTBOX_LIVE_OR_PENDING={live_or_pending_px}')
    if live_or_pending_px:
        problems.append(f'{live_or_pending_px} alter3d.pixel.event.outbox row(s) still live or queued')

# Filestore integrity: every attachment kept on disk exists and matches its SHA-1 checksum.
Attachment = env['ir.attachment'].sudo()
env.cr.execute('SELECT id, store_fname, checksum FROM ir_attachment WHERE store_fname IS NOT NULL')
rows = env.cr.fetchall()
missing, mismatched = [], []
for attachment_id, store_fname, checksum in rows:
    path = Attachment._full_path(store_fname)
    if not os.path.isfile(path):
        missing.append(attachment_id)
        continue
    with open(path, 'rb') as handle:
        if hashlib.sha1(handle.read()).hexdigest() != checksum:
            mismatched.append(attachment_id)
print(f'ATTACHMENTS_CHECKED={len(rows)} MISSING={len(missing)} CHECKSUM_MISMATCH={len(mismatched)}')
if missing or mismatched:
    problems.append(f'filestore: missing ids {missing[:20]}, mismatched ids {mismatched[:20]}')

if problems:
    for problem in problems:
        print(f'QUARANTINE_PROBLEM: {problem}')
    print('QUARANTINE_CHECKS_FAILED')
    sys.exit(1)
else:
    print('QUARANTINE_CHECKS_OK')
