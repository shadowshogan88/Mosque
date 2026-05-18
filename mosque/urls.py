
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include
from My_App.views import AccountLoginView, account_logout, register

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/login/', AccountLoginView.as_view(), name='login'),
    path('accounts/register/', register, name='register'),
    path('accounts/logout/', account_logout, name='account_logout'),
    path('accounts/', include('django.contrib.auth.urls')),
    path('', include('My_App.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
