#Requires -Version 5.1
<#
.SYNOPSIS
    1-Command Switch for Option A: Unhides (-Enable) or Re-Hides (-Disable) the Layl (ليل) Candle Company
    and its Night & Wax UI menus inside alter3d_dev when Amine gives notice.
#>

[CmdletBinding()]
param(
    [switch]$Enable,
    [switch]$Disable
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (($Enable -and $Disable) -or (-not $Enable -and -not $Disable)) {
    throw "Specify either -Enable (unhide Layl for Owners) or -Disable (keep Layl hidden on hold)."
}

$workspaceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$composeFile = Join-Path $workspaceRoot "compose.yaml"
$envFile = Join-Path $workspaceRoot ".env"
$devDb = "alter3d_dev"
if (Test-Path $envFile) {
    foreach ($ln in (Get-Content $envFile)) {
        if ($ln -match '^\s*ODOO_DEV_DB\s*=\s*(.+?)\s*$') { $devDb = $Matches[1].Trim() }
    }
}

$modeVal = if ($Enable) { "enable" } else { "disable" }
$pyToggle = @'
import os
from odoo import Command
mode = os.environ['LAYL_MODE']
co_a = env.ref('alter3d_core.company_alter_3d_print_synthetic')
co_b = env.ref('alter3d_core.company_alter_candle_synthetic').with_context(active_test=False)
ui_grp = env.ref('alter3d_candles.group_alter3d_candle_ui_enabled')
owners = env['res.users'].search([('login', 'in', ('owner1.synthetic', 'owner2.synthetic'))])
if mode == 'enable':
    co_b.sudo().write({'active': True, 'name': 'Layl'})
    for u in owners:
        u.sudo().write({
            'company_ids': [Command.link(co_b.id)],
            'group_ids': [Command.link(ui_grp.id)],
        })
    print('LAYL_ENABLED_FOR_OWNERS')
else:
    for u in env['res.users'].sudo().with_context(active_test=False).search([('company_ids', 'in', [co_b.id])]):
        upd = {'company_ids': [Command.unlink(co_b.id)]}
        if u.company_id.id == co_b.id:
            upd['company_id'] = co_a.id
            upd['company_ids'] = [Command.link(co_a.id), Command.unlink(co_b.id)]
        u.write(upd)
    ui_grp.sudo().write({'user_ids': [Command.clear()]})
    co_b.sudo().write({'active': False, 'name': 'Layl'})
    print('LAYL_HIDDEN_ON_HOLD')
env.cr.commit()
'@

$tmpPy = Join-Path $workspaceRoot "runtime\config\.tmp_toggle_layl.py"
$tmpMount = $tmpPy.Replace('\', '/')
try {
    [System.IO.File]::WriteAllBytes($tmpPy, [System.Text.UTF8Encoding]::new($false).GetBytes($pyToggle))
    & docker compose -f $composeFile run --rm --no-deps -T `
        -v "${tmpMount}:/tmp/toggle_layl.py:ro" `
        -e "LAYL_MODE=$modeVal" `
        odoo-dev sh -c "odoo shell -c /etc/odoo/odoo.conf -d $devDb --no-http < /tmp/toggle_layl.py"
} finally {
    if (Test-Path $tmpPy) { Remove-Item $tmpPy -Force }
}
