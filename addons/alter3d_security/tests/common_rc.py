import logging
import sys
import threading
import traceback

import psycopg2.errors
import odoo
from odoo import api
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.orm.environments import Transaction
from odoo.tests.common import release_test_lock


REFUSAL_ERRORS = (AccessError, ValidationError, UserError)


class MemoryLogCapture(logging.Handler):
    """In-memory logging handler for RC-4 exception/log sentinel leak scanning."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.messages = []

    def emit(self, record):
        try:
            self.messages.append(self.format(record))
        except Exception:
            self.messages.append(str(record.msg))


def assert_refused(case, fn, *args, **kwargs):
    """Assert fn raises one of REFUSAL_ERRORS (safe across Odoo 19 single-class assertRaises)."""
    try:
        fn(*args, **kwargs)
    except REFUSAL_ERRORS as exc:
        return exc
    case.fail(f'Expected one of {REFUSAL_ERRORS} from {fn}, but call succeeded.')


def snapshot_model_counts(env, model_names):
    """RC-5: Capture row counts and ID tuples per model for pre/post DB invariance checks."""
    snap = {}
    for model_name in model_names:
        Model = env[model_name].sudo().with_context(active_test=False)
        ids = Model.search([], order='id asc').ids
        snap[model_name] = (len(ids), tuple(ids))
    return snap


def assert_state_unchanged(case, env, model_names, fn):
    """RC-5: Execute fn() expecting an exception and prove watched DB tables remain untouched."""
    env.flush_all()
    before = snapshot_model_counts(env, model_names)
    raised_exc = None
    try:
        fn()
    except Exception as exc:
        raised_exc = exc
    case.assertIsNotNone(raised_exc, 'Expected an exception during RC-5 state invariance probe.')
    env.flush_all()
    after = snapshot_model_counts(env, model_names)
    case.assertEqual(before, after, f'RC-5 DB state mutated on failed call: {before} != {after}')
    return raised_exc


def assert_all_write_routes_refused(
    case,
    actor_env,
    model_name,
    create_vals=None,
    target_rec=None,
    write_vals=None,
    import_fields=None,
    import_rows=None,
    child_write_fn=None,
    test_unlink=True,
    test_copy=True,
    watch_models=None,
):
    """RC-1: Assert create, write, copy, load() import, child row write, and unlink all refuse."""
    Model = actor_env[model_name]
    watched = list(watch_models or [model_name])

    if create_vals is not None:
        def _try_create():
            Model.create(dict(create_vals))

        exc = assert_state_unchanged(case, actor_env, watched, _try_create)
        case.assertIsInstance(exc, REFUSAL_ERRORS)

    if target_rec is not None:
        rec = Model.browse(target_rec.id)
        if write_vals is not None:
            assert_refused(case, rec.write, dict(write_vals))
        if test_copy:
            assert_refused(case, rec.copy)
        if test_unlink:
            assert_refused(case, rec.unlink)

    if import_fields and import_rows:
        try:
            load_res = Model.load(import_fields, import_rows)
        except REFUSAL_ERRORS:
            pass
        else:
            case.assertFalse(
                load_res.get('ids'),
                f'RC-1 import load() unexpectedly succeeded on {model_name}: {load_res}',
            )

    if child_write_fn is not None:
        assert_refused(case, child_write_fn, actor_env)


def assert_state_forge_refused(case, actor_env, model_name, draft_rec, action_method=None):
    """RC-2: Assert forged state write, approval metadata write, forged _write_guarded, and bad action."""
    Model = actor_env[model_name]
    rec = Model.browse(draft_rec.id)
    initial_state = draft_rec.sudo().state

    assert_refused(case, rec.write, {'state': 'approved'})
    assert_refused(case, rec.write, {'approved_by': actor_env.uid})
    assert_refused(case, rec._write_guarded, {'state': 'approved'}, _token='forged_rpc_token')
    if action_method:
        assert_refused(case, getattr(rec, action_method))

    draft_rec.sudo().invalidate_recordset(['state', 'approved_by', 'approved_at'])
    case.assertEqual(draft_rec.sudo().state, initial_state)
    case.assertFalse(draft_rec.sudo().approved_by)


def assert_two_company_isolation(
    case,
    model_name,
    rec_a,
    rec_b,
    users_by_grant,
    company_a,
    company_b,
    read_fields=None,
    groupby_field='company_id',
):
    """RC-3: Verify 2-company x 5 grant-shape visibility across search, name_search, read, group, web."""
    fields_to_read = read_fields or ['id', 'display_name']

    def _as(user, active_company):
        return api.Environment(
            user.env.cr,
            user.id,
            {'allowed_company_ids': [active_company.id]},
        )

    matrix = [
        ('only_a', company_a, rec_a, rec_b),
        ('only_b', company_b, rec_b, rec_a),
        ('dual', company_a, rec_a, rec_b),
        ('dual', company_b, rec_b, rec_a),
    ]
    for grant_key, active_co, visible_rec, hidden_rec in matrix:
        user = users_by_grant[grant_key]
        u_env = _as(user, active_co)
        Model = u_env[model_name].with_company(active_co.id)

        found_ids = Model.search([('id', 'in', [visible_rec.id, hidden_rec.id])]).ids
        case.assertEqual(
            found_ids,
            [visible_rec.id],
            f'RC-3 search leak for {grant_key} in {active_co.name} on {model_name}',
        )

        # Direct browse().read() on hidden record must raise AccessError
        with case.assertRaises(AccessError):
            Model.browse(hidden_rec.id).read(fields_to_read)

        # Visible record read must succeed
        rows = Model.browse(visible_rec.id).read(fields_to_read)
        case.assertEqual(len(rows), 1)

        # name_search / picker isolation
        ns_ids = [item[0] for item in Model.name_search(domain=[('id', 'in', [visible_rec.id, hidden_rec.id])])]
        case.assertNotIn(hidden_rec.id, ns_ids)
        case.assertIn(visible_rec.id, ns_ids)

        # web_search_read & formatted_read_group isolation
        wsr = Model.web_search_read(
            domain=[('id', 'in', [visible_rec.id, hidden_rec.id])],
            specification={f: {} for f in fields_to_read if f != 'id'},
        )
        case.assertEqual([r['id'] for r in wsr['records']], [visible_rec.id])

        groups = Model.formatted_read_group(
            domain=[('id', 'in', [visible_rec.id, hidden_rec.id])],
            groupby=[groupby_field],
            aggregates=['__count'],
        )
        group_co_ids = set()
        for g in groups:
            val = g.get(groupby_field)
            if isinstance(val, (list, tuple)) and val:
                group_co_ids.add(val[0])
            elif isinstance(val, int):
                group_co_ids.add(val)
        case.assertNotIn(
            (company_b if active_co == company_a else company_a).id,
            group_co_ids,
        )

    # No-grant / company-c user sees neither A nor B
    if 'no_grant' in users_by_grant:
        no_user = users_by_grant['no_grant']
        no_co = no_user.company_id
        u_env = _as(no_user, no_co)
        Model = u_env[model_name].with_company(no_co.id)
        case.assertFalse(Model.search([('id', 'in', [rec_a.id, rec_b.id])]))
        with case.assertRaises(AccessError):
            Model.browse(rec_a.id).read(fields_to_read)
        with case.assertRaises(AccessError):
            Model.browse(rec_b.id).read(fields_to_read)


def assert_no_sentinel_leak(case, env, sentinels, fn):
    """RC-4: Verify refused operation does not echo sentinels in exception, logs, ir.logging, or chatter."""
    handler = MemoryLogCapture()
    root_logger = logging.getLogger('odoo')
    root_logger.addHandler(handler)
    exc_text = ''
    try:
        try:
            fn()
        except Exception as exc:
            exc_text = str(exc)
    finally:
        root_logger.removeHandler(handler)

    env.flush_all()
    log_blob = '\n'.join(handler.messages)
    ir_logs = '\n'.join(env['ir.logging'].sudo().search([], order='id desc', limit=50).mapped('message'))
    mail_msgs = '\n'.join(env['mail.message'].sudo().search([], order='id desc', limit=50).mapped('body'))

    for sentinel in sentinels:
        case.assertNotIn(sentinel, exc_text, f'RC-4 exception leaked sentinel: {sentinel}')
        case.assertNotIn(sentinel, log_blob, f'RC-4 Python log leaked sentinel: {sentinel}')
        case.assertNotIn(sentinel, ir_logs, f'RC-4 ir.logging leaked sentinel: {sentinel}')
        case.assertNotIn(sentinel, mail_msgs, f'RC-4 mail.message leaked sentinel: {sentinel}')


def run_two_cursor_race(dbname, fn_one, fn_two, retry_serialization=False, registry=None):
    """RC-7: Execute two concurrent real PostgreSQL cursor transactions synchronized on a Barrier."""
    barrier = threading.Barrier(2, timeout=15)
    results = [None, None]
    errors = [None, None]
    pool = odoo.sql_db.db_connect(dbname)
    retry_excs = (
        psycopg2.errors.SerializationFailure,
        psycopg2.errors.LockNotAvailable,
        psycopg2.errors.DeadlockDetected,
    )

    def _worker(idx, fn):
        for attempt in range(5):
            try:
                with pool.cursor() as cr:
                    if registry is not None and cr.transaction is None:
                        cr.transaction = Transaction(registry)
                    results[idx] = fn(cr, barrier if attempt == 0 else None)
                    cr.commit()
                return
            except retry_excs as exc:
                if retry_serialization and attempt < 4:
                    continue
                errors[idx] = exc
                return
            except Exception as exc:
                errors[idx] = exc
                return

    t1 = threading.Thread(target=_worker, args=(0, fn_one), daemon=True)
    t2 = threading.Thread(target=_worker, args=(1, fn_two), daemon=True)
    with release_test_lock():
        t1.start()
        t2.start()
        t1.join(timeout=20)
        t2.join(timeout=20)
    if t1.is_alive() or t2.is_alive():
        frames = sys._current_frames()
        stacks = []
        for th_name, th in (('t1', t1), ('t2', t2)):
            if th.is_alive() and th.ident in frames:
                stacks.append(f'--- {th_name} ---\n' + ''.join(traceback.format_stack(frames[th.ident])))
        raise TimeoutError(
            f'RC-7 worker threads timed out (t1_alive={t1.is_alive()}, t2_alive={t2.is_alive()})\n'
            + '\n'.join(stacks)
        )
    return results, errors


def assert_company_validator_reflection(case, env, model_prefixes=('alter3d.',)):
    """RC-9: Verify every company-owned alter3d.* model enforces _check_company_auto & validator mixin."""
    for model_name, _model_cls in env.registry.items():
        if not any(model_name.startswith(prefix) for prefix in model_prefixes):
            continue
        model = env[model_name]
        if model._abstract or not model._auto:
            continue
        if 'company_id' not in model._fields:
            continue
        case.assertTrue(
            model._check_company_auto,
            f'RC-9: {model_name} has company_id but _check_company_auto is False',
        )
        case.assertTrue(
            issubclass(type(model), type(env['alter3d.company.validator.mixin'])),
            f'RC-9: {model_name} has company_id but does not inherit alter3d.company.validator.mixin',
        )
        company_field = model._fields['company_id']
        case.assertTrue(
            company_field.required or (company_field.related and company_field.store),
            f'RC-9: {model_name}.company_id must be required=True or stored related',
        )
