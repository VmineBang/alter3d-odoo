from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError


_PRIVILEGED_IMD_MODELS = frozenset({
    'ir.cron',
    'ir.actions.server',
    'ir.rule',
    'ir.model.access',
})


def _refuse_technical_mutation():
    # Refusals run before any write, so there is no cache to flush; flushing here would let an
    # unprivileged caller drop every worker cache in a loop.
    raise AccessError(_(
        'Seul le Propriétaire Principal (ou la console serveur) peut modifier les actions planifiées, '
        'actions serveur ou règles d’accès techniques.'
    ))


def _alter3d_check_privileged_technical_mutation(env):
    """Gate for models that can run code or widen access.

    A scheduled action runs as its cron user (uid 1 by default), so whoever can edit it
    runs code with no access checks. Record rules and ACLs decide who sees what. Once a
    Primary Owner is bound, only that Primary Owner (or the server console) may change
    them; the bootstrap admin may never.

    Never trust client-supplied ``install_mode`` context here (F1): real module install
    and upgrade run under ``env.su`` / ``SUPERUSER_ID``.
    """
    if env.su or env.uid == SUPERUSER_ID or not env.registry.ready:
        return
    settings_model = env['alter3d.security.settings'].sudo()
    settings = settings_model.get_settings()
    if settings_model._is_bootstrap_admin_record(env.user, bootstrap_login=settings.bootstrap_admin_login):
        _refuse_technical_mutation()
    holders = settings_model._active_primary_owner_holders()
    if holders:
        if env.uid not in holders.ids:
            _refuse_technical_mutation()
        return
    bound = settings.primary_security_admin_user_id
    if bound and env.uid != bound.id:
        _refuse_technical_mutation()


def _unshipped_code_server_action_ids(env, action_ids):
    """Return ids of ``state='code'`` server actions that are NOT backed by an installed module XMLID."""
    if not action_ids:
        return set()
    installed_modules = env['ir.module.module'].sudo().search([('state', '=', 'installed')]).mapped('name')
    shipped_ids = set(
        env['ir.model.data'].sudo().search([
            ('model', '=', 'ir.actions.server'),
            ('res_id', 'in', list(action_ids)),
            ('module', 'in', installed_modules),
        ]).mapped('res_id')
    )
    return set(action_ids) - shipped_ids


def _collect_reachable_server_actions(actions):
    """Collect ``actions`` and every transitively reachable child in ``child_ids`` (cycle-safe)."""
    seen_ids = set()
    frontier = list(actions.sudo())
    collected = actions.sudo().browse()
    while frontier:
        act = frontier.pop()
        if act.id in seen_ids:
            continue
        seen_ids.add(act.id)
        collected |= act
        if act.state == 'multi' and act.child_ids:
            for child in act.child_ids:
                if child.id not in seen_ids:
                    frontier.append(child)
    return collected


def _owned_cron_action_ids(env, settings_model, settings):
    """Ids of the server actions that belong to the caller's own scheduled jobs (child actions included).

    Odoo's cron runner executes a job's server action under ``cron.user_id``. Only the Primary Owner or the
    server console can create or edit a job, so a job that names the caller was handed to them on purpose.
    A bootstrap admin or an inactive user never gets this exemption, and neither does a job of another user.
    """
    user = env.user
    if not user.active or settings_model._is_bootstrap_admin_record(
        user, bootstrap_login=settings.bootstrap_admin_login
    ):
        return set()
    crons = env['ir.cron'].sudo().search([('user_id', '=', env.uid)])
    return set(_collect_reachable_server_actions(crons.ir_actions_server_id).ids)


class IrCron(models.Model):
    _inherit = 'ir.cron'

    @api.model_create_multi
    def create(self, vals_list):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().create(vals_list)

    def write(self, vals):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().write(vals)

    def unlink(self):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().unlink()

    def method_direct_trigger(self):
        """Run Manually executes the job as its cron user, so it needs the authority that editing it needs.

        Odoo's scheduler tick (``_process_jobs`` -> ``_process_job`` -> ``_run_job``) never calls this method,
        so refusing every non-holder here cannot stop a scheduled run. A job owned by an ordinary user is no
        exception: that user's job runs on the scheduler, not through this button.
        """
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().method_direct_trigger()


class IrActionsServer(models.Model):
    _inherit = 'ir.actions.server'

    @api.model_create_multi
    def create(self, vals_list):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().create(vals_list)

    def write(self, vals):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().write(vals)

    def unlink(self):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().unlink()

    def run(self):
        """Allow installed-module non-cron server actions under the caller's own env; refuse ad-hoc code or cron actions.

        A scheduled job runs its action as ``cron.user_id``, so the job's own user may run that job's action
        (and its child actions). Any other non-holder still needs the Primary Owner, and the bootstrap admin never runs one.
        """
        env = self.env
        if not (env.su or env.uid == SUPERUSER_ID) and env.registry.ready:
            reachable = _collect_reachable_server_actions(self)
            cron_actions = reachable.filtered(lambda action: action.usage == 'ir_cron')
            code_actions = reachable.filtered(lambda action: action.state == 'code')
            if cron_actions or code_actions:
                settings_model = env['alter3d.security.settings'].sudo()
                settings = settings_model.get_settings()
                if settings_model._is_bootstrap_admin_record(env.user, bootstrap_login=settings.bootstrap_admin_login):
                    _refuse_technical_mutation()
                blocked_cron_ids = set(cron_actions.ids)
                blocked_code_ids = _unshipped_code_server_action_ids(env, code_actions.ids)
                if blocked_cron_ids or blocked_code_ids:
                    owned_ids = _owned_cron_action_ids(env, settings_model, settings)
                    if (blocked_cron_ids | blocked_code_ids) - owned_ids:
                        _alter3d_check_privileged_technical_mutation(env)
        return super().run()


class IrRule(models.Model):
    _inherit = 'ir.rule'

    @api.model_create_multi
    def create(self, vals_list):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().create(vals_list)

    def write(self, vals):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().write(vals)

    def unlink(self):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().unlink()


class IrModelAccess(models.Model):
    _inherit = 'ir.model.access'

    @api.model_create_multi
    def create(self, vals_list):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().create(vals_list)

    def write(self, vals):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().write(vals)

    def unlink(self):
        _alter3d_check_privileged_technical_mutation(self.env)
        return super().unlink()


class IrModelData(models.Model):
    _inherit = 'ir.model.data'

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('model') in _PRIVILEGED_IMD_MODELS for vals in vals_list):
            _alter3d_check_privileged_technical_mutation(self.env)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('model') in _PRIVILEGED_IMD_MODELS or any(
            rec.model in _PRIVILEGED_IMD_MODELS for rec in self.sudo()
        ):
            _alter3d_check_privileged_technical_mutation(self.env)
        return super().write(vals)

    def unlink(self):
        if any(rec.model in _PRIVILEGED_IMD_MODELS for rec in self.sudo()):
            _alter3d_check_privileged_technical_mutation(self.env)
        return super().unlink()
