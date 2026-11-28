"""The app as web servers ask for it. `geneseeer serve` hands this to the web server (config/web.py)."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()
