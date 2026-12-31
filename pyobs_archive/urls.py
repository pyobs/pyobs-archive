"""pyobs_archive URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/2.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.views import LoginView
from django.urls import include, path
from django.views.decorators.csrf import ensure_csrf_cookie
from pyobs_auth.views import admin_login

urlpatterns = [
    path('', include('pyobs_archive.frontend.urls')),
    path('frames/', include('pyobs_archive.api.urls')),
    path('admin/login/', admin_login),
    path('admin/', admin.site.urls),
    # pyobs-core takes the CSRF cookie for uploads from this page, also when it has no form
    path('accounts/login/', ensure_csrf_cookie(LoginView.as_view()), name='login'),
    path('accounts/', include('django.contrib.auth.urls')),
    path('accounts/keycloak/', include('pyobs_auth.urls')),
]
