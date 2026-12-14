import mimetypes

from django.apps import AppConfig

# The type of each kind of file that is served by its name: the pictures under media/ (security.media) and, under
# `geneseeer dev`, the app's own scripts, styles and fonts (WhiteNoise serves those otherwise, by a list of its own).
# Python knows a type from a short list of its own and from the system's /etc/mime.types, which a system may lack:
# before 3.13 it knows WebP only from there, and run from the source on Ubuntu 22.04 and Rocky Linux 10 every picture
# went out as application/octet-stream, with nosniff. So these are told to it as the app starts, whatever the system says.
SERVED = {'.webp': 'image/webp', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
          '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.txt': 'text/plain'}


class InventoryConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'inventory'

    def ready(self):
        from . import downloads          # noqa: F401  (a file goes when its row does, however the row goes: see downloads._let_go)
        from . import logins             # noqa: F401  (a person's email login is kept in step with them: see logins.people_changed)
        from . import permissions        # noqa: F401  (a login's own permissions go with it: see permissions.let_go)
        for ending, kind in SERVED.items():
            mimetypes.add_type(kind, ending)
        from django.http import FileResponse

        from config import web
        FileResponse.block_size = web.PIECE         # how much of a file goes out at a time, whatever sends it (web.PIECE says why)
