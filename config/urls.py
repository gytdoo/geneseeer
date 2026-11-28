from django.contrib.auth.views import LogoutView
from django.urls import include, path

from inventory import security

urlpatterns = [
    path('accounts/login/', security.Login.as_view(), name='login'),
    path('accounts/logout/', LogoutView.as_view(), name='logout'),
    path('accounts/password/', security.choose_password, name='password'),
    path('accounts/setup/', security.setup_account, name='setup_account'),
    path('welcome/<str:word>/', security.welcome),
    path('media/<path:path>', security.media),
    path('brand/<str:name>', security.brand),
    path('robots.txt', security.robots),
    path('', include('inventory.urls')),
]
