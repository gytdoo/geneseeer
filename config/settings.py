"""Django settings for Geneseeer.

Nothing here is meant to be edited on a host. What a host can change (port, names, backups, login limits, the
name and colors) is in the data folder's hosting.json, edited from Settings (Server, Backups, Users and Appearance);
see config/hosting.py.
Safe by default: developer mode is on only under `geneseeer dev`.
"""
import os

from . import hosting

DATA_DIR = hosting.DATA
DATA_DIR.mkdir(parents=True, exist_ok=True)
try:
    DATA_DIR.chmod(0o700)       # logins, sessions, photos, the log and backups: for the account that runs Geneseeer, nobody else on the machine
except OSError:
    pass                        # a folder this account does not own: who may look in is for its owner to say
HOSTING = hosting.RUNNING              # the hosting settings this process started with

# The secret key lives in the data folder and is made the first time the app runs (hosting.secret_key).
SECRET_KEY = hosting.secret_key()

DEBUG = hosting.MODE == 'dev'           # only ever under `geneseeer dev`, which listens on this machine alone


# The names and addresses this machine answers to are looked up afresh as they change (a laptop moving between
# networks, a new DHCP lease), together with any extra names saved on the Server page. See hosting.AllowedHosts.
ALLOWED_HOSTS = hosting.AllowedHosts()

# Cookies: never readable across sites. One handed out over https is marked secure as it goes (security.Headers),
# so there is no setting for https to get wrong: a visit that came through the https proxy is known as one,
# because the proxy says so and only the proxy is believed (web.ProxyInFront).
# Each is named for this copy (hosting.cookie_prefix): Django's own, the app's, and those the pages' scripts keep,
# which take the start of their names from the page (data-cookies). Another copy on the same machine has its own.
COOKIE_PREFIX = hosting.cookie_prefix(hosting.installation())
SESSION_COOKIE_NAME = COOKIE_PREFIX + 'sessionid'
CSRF_COOKIE_NAME = COOKIE_PREFIX + 'csrftoken'
MESSAGE_STORAGE = 'inventory.security.Messages'
SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_FAILURE_VIEW = 'inventory.security.refused'        # says why in the app's own words, and what a proxy in front may be missing
SESSION_COOKIE_AGE = 60 * 60 * 24 * HOSTING['session_days']
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'

# What a request carries in its own fields is small (the largest is what a form on the map sends). A picture or
# file larger than this is kept on disk while it is read rather than in memory; each page says how big one may be.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# On disk means in the data folder (hosting.uploads): a backup being uploaded is hundreds of megabytes.
FILE_UPLOAD_TEMP_DIR = hosting.uploads()
# What is kept of them (a file for Downloads, a picture) is for the account that runs Geneseeer, as the data folder
# is: left to itself Django makes each file readable by every account on the machine, whatever this one's umask.
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
FILE_UPLOAD_HANDLERS = ['inventory.uploads.InMemory', 'inventory.uploads.OnDisk']       # (each file's checksum worked out as it arrives, and the disk watched: inventory/uploads.py)
# A list edited in place is one form with a few fields for every row. Its script sends only the rows that were
# changed; without the script it sends them all, and Django's usual 1,000 fields would be a list of 150 people.
# (Only a login that may change something can send more than a form's worth, but for a photo of one's own: see security.Limits.)
DATA_UPLOAD_MAX_NUMBER_FIELDS = 50_000


INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'inventory.apps.InventoryConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'inventory.security.Compress',                       # text is sent compressed, whatever serves it below
    'whitenoise.middleware.WhiteNoiseMiddleware',        # serves the app's own CSS and JS, no web server needed
    'inventory.security.Headers',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'inventory.links.Where',                             # where each request comes from, for files kept in the network
    'inventory.security.Limits',                         # after the login is known, before anything sent is read
    'inventory.logins.Gate',                             # a login let go of is logged out
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'inventory.access.pages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


def untrusted_schema():
    """Whether this SQLite makes the app's tables with trusted_schema off: nothing written into the database's own schema
    may then call a function that changes anything. Some (Debian 12's, 3.40) take their own JSON_VALID, which Django
    writes into the check of every JSON field, for such a function, and so make none of them. There it is left on, as
    SQLite has it of itself; a backup brought in holds no trigger, view or virtual table all the same (backups.check)."""
    import sqlite3
    db = sqlite3.connect(':memory:')
    try:
        db.execute('PRAGMA trusted_schema = OFF')
        db.execute('CREATE TABLE made (kept text CHECK ((JSON_VALID("kept") OR "kept" IS NULL)))')         # (as Django writes one)
        return True
    except sqlite3.Error:
        return False
    finally:
        db.close()


DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DATA_DIR / 'db.sqlite3',
        # A save takes its turn at the start and waits for another to finish, so two at once never collide midway.
        'OPTIONS': {'transaction_mode': 'IMMEDIATE', 'timeout': 20, 'init_command': 'PRAGMA trusted_schema = OFF' if untrusted_schema() else ''},
    }
}


# Who may log in is Django's own check, and the app's: an email login only while email logins are on and while it is
# its person's (inventory/logins.py).
AUTHENTICATION_BACKENDS = ['inventory.logins.Backend']

# Passwords are kept hashed as Django keeps them, with PBKDF2 and no other way. Everyone chooses their own: the app makes none.
PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher']

AUTH_PASSWORD_VALIDATORS = [          # (six characters or more, and nothing else)
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 6},
    },
]


LANGUAGE_CODE = 'en-us'

# The time zone (Settings → Server), by the name this machine's own zone files have for it: Django will not start with
# one they lack (US/Central, on a system that keeps the older names apart, is America/Chicago: hosting.zone_here). A
# machine that keeps no zone files at all has the clock the log is written by read the program's own (TZDIR).
TIME_ZONE = hosting.zone_here(HOSTING['timezone']) or HOSTING['timezone']
if not hosting.SYSTEM_ZONES.is_dir() and hosting.own_zones():
    os.environ['TZDIR'] = str(hosting.own_zones())

USE_I18N = False          # English only: no translation machinery

USE_TZ = True


STATIC_URL = 'static/'
WHITENOISE_USE_FINDERS = True           # straight from the app folders: no "collectstatic" step to forget
WHITENOISE_AUTOREFRESH = DEBUG
# Every script and style is asked for by an address that carries a fingerprint of its contents ({% asset %}), so a
# browser can keep each for a year: a changed file has a new address. (What a stylesheet asks for carries none:
# the one font, which is given a new name if it ever changes, and the map library's own stylesheets, whose
# address carries the library's version instead: vendor.css.)
WHITENOISE_MAX_AGE = 0 if DEBUG else 365 * 24 * 3600
MEDIA_URL = 'media/'                    # tracing images, photos and model pictures: served by security.media, to logins that may see them
MEDIA_ROOT = DATA_DIR / 'media'

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'map'
LOGOUT_REDIRECT_URL = 'login'


# Wrong-password counts are kept in memory: those for a login name in one place, those for an address in another,
# so that neither can be crowded out by a flood of the other. Room for plenty in each.
CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'logins', 'OPTIONS': {'MAX_ENTRIES': 200_000}},
    'addresses': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'addresses', 'OPTIONS': {'MAX_ENTRIES': 200_000}},
}
