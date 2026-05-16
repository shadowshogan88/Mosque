from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('api/prayer-times/', views.prayer_times_api, name='prayer_times_api'),
    path('dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('dashboard/cms/', views.cms_sections, name='cms_sections'),
    path('dashboard/cms/import/', views.import_templates, name='import_templates'),
    path('account/dashboard/', views.user_dashboard, name='user_dashboard'),
    path('contact/submit/', views.contact_submit, name='contact_submit'),
    path('<path:template_path>', views.public_template_page, name='public_template_page'),
]
