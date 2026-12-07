from contextlib import contextmanager


# Module-private transition tokens. Never accepted from RPC or client context.
REPAIR_TOKEN = object()
REPAIR_LINE_TOKEN = object()
PM_RULE_TOKEN = object()
PART_LINE_TOKEN = object()
HOUR_LOG_TOKEN = object()

OWNER_GROUP = 'alter3d_security.group_alter3d_owner'
MANAGER_GROUP = 'alter3d_security.group_alter3d_manager'
TECHNICIAN_GROUP = 'alter3d_security.group_alter3d_technician'
PRODUCTION_GROUP = 'alter3d_security.group_alter3d_production'
OPERATOR_GROUP = 'alter3d_security.group_alter3d_printer_operator'
SALES_GROUP = 'alter3d_security.group_alter3d_sales'

MAINT_STAFF_GROUPS = (OWNER_GROUP, MANAGER_GROUP, TECHNICIAN_GROUP)


@contextmanager
def authorized_maintenance_cursor(cr):
    """Reentrant server-only cursor depth guard (unforgeable from RPC client context)."""
    depth = getattr(cr, '_alter3d_maint_auth_depth', 0)
    cr._alter3d_maint_auth_depth = depth + 1
    try:
        yield
    finally:
        cr._alter3d_maint_auth_depth = depth


def is_maintenance_authorized(env):
    return getattr(env.cr, '_alter3d_maint_auth_depth', 0) > 0
