from . import models


def post_init_hook(env):
    env['alter3d.dz.commune'].sudo()._seed_1541_algerian_communes()
