# What goes into the single-file binary. Used by deploy/build.sh.
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = os.path.abspath(os.path.join(SPECPATH, '..'))
# (tzdata: the time zones, which Python reads by name where the system lacks one, and so never imports where the
# packaging tool can see it: its modules, one for each folder of zones, and its files, the zones themselves.)
ours = ['inventory', 'config', 'whitenoise', 'cheroot', 'tzdata']

# What is left out, because the app never loads it. The packaging tool takes in everything a library could ever
# import; this app uses a corner of each. The list was made by measuring: a server run under the build's own
# Python and walked through its pages, exports, uploads and backups (testing/walk.py), and what it had loaded by
# the end compared with what was packed. Only whole pieces with a known reason are listed, not every module
# that happened to go unused. deploy/build.sh walks the finished binary the same way, so a piece that turns out
# to be needed after all stops the build: take it off this list and build again.
LEFT_OUT = '''
    cheroot.test django.test unittest doctest pdb bdb pydoc pydoc_data
    django.contrib.staticfiles.testing django.contrib.messages.test

    django.contrib.admin django.contrib.admindocs django.contrib.gis django.contrib.postgres django.contrib.flatpages
    django.contrib.redirects django.contrib.humanize
    django.db.backends.mysql django.db.backends.oracle django.db.backends.postgresql
    django.core.servers wsgiref.simple_server http.server whitenoise.runserver_nostatic
    django.core.management.templates django.utils.archive
    django.contrib.auth.management.commands.changepassword django.contrib.auth.management.commands.createsuperuser
    django.contrib.contenttypes.management.commands.remove_stale_contenttypes
    django.contrib.staticfiles.management.commands.collectstatic django.contrib.staticfiles.management.commands.findstatic
    django.contrib.staticfiles.management.commands.runserver

    reportlab.graphics charset_normalizer

    tkinter _pydecimal _pydatetime tarfile asyncio.windows_events asyncio.windows_utils asyncio.proactor_events

    PIL.ImageCms PIL._imagingcms PIL.ImageQt PIL.ImageTk PIL._imagingtk PIL.ImageWin PIL.ImageShow PIL.ImageGrab PIL.PSDraw
    PIL.PdfParser PIL._avif
'''.split()
# (In order: what only tests use, which the binary cannot run; Django's admin and other optional apps, databases
# other than SQLite, its development server and the commands for developing with it; drawing charts and barcodes
# into a PDF, and guessing the encoding of text that is not UTF-8; Python's stand-ins for parts that are compiled
# in, tar files and Windows; color management and showing pictures in a window.)
# Django's own commands: the app runs two (migrate, and clearsessions, which is not one of these).
LEFT_OUT += ['django.core.management.commands.' + name for name in '''
    check compilemessages createcachetable dbshell diffsettings dumpdata flush inspectdb loaddata makemessages makemigrations
    optimizemigration runserver sendtestemail shell showmigrations sqlflush sqlmigrate sqlsequencereset squashmigrations startapp
    startproject test testserver'''.split()]
# Pictures: four formats are accepted (inventory/pictures.py), and a photo's own notes (which way up it was taken)
# are read as TIFF. The readers and writers for every other format stay out, but MPO's (a camera's JPEG with a second
# picture in it: pictures.PHOTOS), and BMP's and PPM's, which the picture library loads at its start with its first few.
LEFT_OUT += ['PIL.' + name + 'ImagePlugin' for name in '''
    Avif Blp BufrStub Cur Dcx Dds Eps Fits Fli Fpx Ftex Gbr GribStub Hdf5Stub Icns Ico Im Imt Iptc Jpeg2K McIdas Mic Mpeg Msp Palm
    Pcd Pcx Pdf Pixar Psd Qoi Sgi Spider Sun Tga Wmf Xbm Xpm XVThumb'''.split()]

a = Analysis(
    [os.path.join(root, 'deploy', 'binary.py')], pathex=[root],
    datas=collect_data_files('inventory')                                                                 # templates, scripts, styles, typefaces (the PDF exports' too: exports.FONTS)
          + collect_data_files('tzdata')                                                                  # the time zones (config/hosting.py)
          + [(os.path.join(root, '.build', 'NOTICES.txt'), 'config'),                                     # the licenses of what is inside (config/notices.py)
             (os.path.join(root, '.build', 'BUILD'), 'config')],                                          # which commit it was built from
    hiddenimports=[m for name in ours for m in collect_submodules(name) if not m.startswith(tuple(LEFT_OUT))],     # including the database migrations
    excludes=LEFT_OUT,
)
# Everyday system libraries are left out so the host's own are used. Copies from the build machine would
# tie the binary to that machine's (possibly much newer) system. And the compiled halves of what is left out above.
a.binaries = [b for b in a.binaries if not os.path.basename(b[0]).startswith(('libstdc++', 'libgcc_s', 'libz.so', 'libavif', 'liblcms2'))]

# Django is collected with its source code, every language's translations and the data of parts this app does not
# use: thousands of small files unpacked at every start. The code runs from its compiled form, the app is English
# only and has its own pages; what Django needs as files are its templates and its list of common passwords.
unused = ('/locale/', 'django/contrib/admin', 'django/contrib/gis', 'django/contrib/admindocs', 'django/contrib/postgres',
          'django/contrib/humanize', 'django/contrib/flatpages', 'django/contrib/redirects', 'django/contrib/sitemaps',
          'django/conf/app_template', 'django/conf/project_template', 'django/forms/jinja2', '.dist-info/RECORD')
at = lambda d: d[0].replace(os.sep, '/')
a.datas = [d for d in a.datas if not any(part in at(d) for part in unused) and not (at(d).startswith('django/') and at(d).endswith('.py'))]

exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name='geneseeer', console=True, upx=False)
