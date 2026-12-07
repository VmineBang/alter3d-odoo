import inspect

import psycopg2

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError


class Alter3dRetryableJobError(Exception):
    """Explicit retryable transient failure for deterministic RC-8 retry tests."""


DEFAULT_RETRY_EXCEPTIONS = (
    Alter3dRetryableJobError,
    psycopg2.OperationalError,
    RuntimeError,
)


def _is_bootstrap_or_superuser(env, user):
    """Return True if user is empty, inactive, SUPERUSER_ID, or bootstrap admin."""
    if not user:
        return True
    user_sudo = user.sudo()
    if not user_sudo.exists() or not user_sudo.active:
        return True
    if user_sudo.id == SUPERUSER_ID or user_sudo.login == 'admin':
        return True
    admin_user = env.ref('base.user_admin', raise_if_not_found=False)
    if admin_user and user_sudo.id == admin_user.id:
        return True
    return False


def assert_non_superuser_actor(env, company=None):
    """Refuse env.su, SUPERUSER_ID, bootstrap admin, or ungranted company context."""
    if env.su:
        raise AccessError(env._('Queued execution refuses superuser/sudo context (env.su=True).'))
    if env.uid == SUPERUSER_ID:
        raise AccessError(env._('Queued execution refuses SUPERUSER_ID.'))
    user_sudo = env.user.sudo()
    if not user_sudo.exists() or not user_sudo.active:
        raise AccessError(env._('Queued execution refuses missing or inactive user.'))
    if user_sudo.login == 'admin':
        raise AccessError(env._("Queued execution refuses bootstrap 'admin' account."))
    admin_user = env.ref('base.user_admin', raise_if_not_found=False)
    if admin_user and user_sudo.id == admin_user.id:
        raise AccessError(env._('Queued execution refuses bootstrap recovery administrator account.'))
    if company is not None:
        company_id = company.id if isinstance(company, models.BaseModel) else int(company)
        if not company_id or company_id not in user_sudo.company_ids.ids:
            raise AccessError(env._('Acting user is not granted access to the job owning company.'))


def run_with_explicit_actor(
    job,
    callback=None,
    max_retries=1,
    retry_exceptions=DEFAULT_RETRY_EXCEPTIONS,
):
    """Public helper executing an alter3d.job.queue record under its persisted actor."""
    return job.run_with_explicit_actor(
        callback=callback,
        max_retries=max_retries,
        retry_exceptions=retry_exceptions,
    )


class Alter3dJobQueue(models.Model):
    """VR-10 / RC-8 durable job queue binding every job & retry to a non-superuser actor."""

    _name = 'alter3d.job.queue'
    _description = 'ALTER3D Non-Superuser Job Queue'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'

    def _default_acting_user_id(self):
        if _is_bootstrap_or_superuser(self.env, self.env.user) or self.env.su:
            return False
        return self.env.user

    name = fields.Char(required=True, default='Queued Job')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    acting_user_id = fields.Many2one(
        'res.users',
        string='Acting User',
        required=True,
        index=True,
        check_company=True,
        default=_default_acting_user_id,
    )
    state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('running', 'Running'),
            ('done', 'Done'),
            ('failed', 'Failed'),
        ],
        string='State',
        required=True,
        default='pending',
        index=True,
    )
    attempts = fields.Integer(string='Attempts', default=0, required=True)
    payload_json = fields.Text(string='Payload JSON', default='{}')
    last_error = fields.Text(string='Last Error')
    executed_uid = fields.Integer(string='Last Executed User ID', readonly=True)
    executed_company_id = fields.Many2one(
        'res.company',
        string='Last Executed Company',
        readonly=True,
    )

    @api.model
    def _assert_valid_actor_and_company(self, actor, company_id):
        if not actor:
            raise AccessError(_('Explicit non-superuser acting_user_id is required.'))
        actor_sudo = actor.sudo()
        if not actor_sudo.exists() or not actor_sudo.active:
            raise AccessError(_('Acting user must exist and be active.'))
        if actor_sudo.id == SUPERUSER_ID or actor_sudo.login == 'admin':
            raise AccessError(_("SUPERUSER_ID and 'admin' cannot be assigned as acting_user_id."))
        admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
        if admin_user and actor_sudo.id == admin_user.id:
            raise AccessError(_('Bootstrap recovery admin cannot be assigned as acting_user_id.'))
        if not company_id or company_id not in actor_sudo.company_ids.ids:
            raise AccessError(_('Acting user is not granted access to the job owning company.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'company_id' in vals:
                company_id = vals['company_id']
            else:
                company_id = self.default_get(['company_id']).get('company_id') or self.env.company.id
            if not company_id:
                raise AccessError(_('Owning company is mandatory for alter3d.job.queue.'))

            if 'acting_user_id' in vals:
                actor_id = vals['acting_user_id']
            else:
                default_actor = self._default_acting_user_id()
                actor_id = default_actor.id if default_actor else False
            if not actor_id:
                raise AccessError(_('Explicit non-superuser acting_user_id is required for alter3d.job.queue.'))

            actor = self.env['res.users'].sudo().browse(actor_id)
            self._assert_valid_actor_and_company(actor, company_id)

        return super().create(vals_list)

    def write(self, vals):
        if 'company_id' in vals or 'acting_user_id' in vals:
            for rec in self:
                eff_company_id = vals['company_id'] if 'company_id' in vals else rec.company_id.id
                eff_actor_id = vals['acting_user_id'] if 'acting_user_id' in vals else rec.acting_user_id.id
                if not eff_actor_id:
                    raise AccessError(_('acting_user_id cannot be cleared on alter3d.job.queue.'))
                actor = self.env['res.users'].sudo().browse(eff_actor_id)
                self._assert_valid_actor_and_company(actor, eff_company_id)
        return super().write(vals)

    @api.private
    def run_with_explicit_actor(
        self,
        callback=None,
        max_retries=1,
        retry_exceptions=DEFAULT_RETRY_EXCEPTIONS,
    ):
        """Execute callback strictly under persisted acting_user_id + company_id, including on retries."""
        self.ensure_one()

        # Refuse superuser, sudo, bootstrap admin, or ungranted dispatcher contexts before any write.
        assert_non_superuser_actor(self.env, company=self.company_id.id if self.company_id else False)

        job_id = self.id
        max_attempts = 1 + max(0, int(max_retries))

        for attempt in range(1, max_attempts + 1):
            # Re-read persisted actor and company on every attempt/retry so context never falls back to uid=1.
            self.env['alter3d.job.queue'].invalidate_model(['company_id', 'acting_user_id', 'state', 'attempts'])
            fresh_job = self.browse(job_id)
            if not fresh_job.exists():
                raise AccessError(_('Queued job record no longer exists.'))

            company = fresh_job.company_id
            actor = fresh_job.acting_user_id
            self._assert_valid_actor_and_company(actor, company.id if company else False)

            actor_base_env = self.env(user=actor.id, su=False)
            actor_env = (
                fresh_job.with_env(actor_base_env)
                .with_company(company.id)
                .with_context(allowed_company_ids=[company.id])
                .env
            )
            assert_non_superuser_actor(actor_env, company=company)
            if (
                actor_env.company.id != company.id
                or actor_env.context.get('allowed_company_ids') != [company.id]
            ):
                raise AccessError(_('Actor company context mismatch; execution refused.'))

            job_as_actor = actor_env['alter3d.job.queue'].browse(job_id)
            job_as_actor.write({'state': 'running', 'attempts': attempt})

            try:
                if callback is None:
                    result = (actor_env.uid, actor_env.su, actor_env.company.id)
                else:
                    param_count = len(inspect.signature(callback).parameters)
                    if param_count >= 2:
                        result = callback(actor_env, job_as_actor)
                    else:
                        result = callback(actor_env)
                job_as_actor.write({
                    'state': 'done',
                    'last_error': False,
                    'executed_uid': actor_env.uid,
                    'executed_company_id': actor_env.company.id,
                })
                return result
            except retry_exceptions as exc:
                safe_err = f'{type(exc).__name__}: {str(exc)[:200]}'
                if attempt < max_attempts:
                    job_as_actor.write({'state': 'pending', 'last_error': safe_err})
                    continue
                job_as_actor.write({'state': 'failed', 'last_error': safe_err})
                raise
            except Exception as exc:
                safe_err = f'{type(exc).__name__}: {str(exc)[:200]}'
                job_as_actor.write({'state': 'failed', 'last_error': safe_err})
                raise
