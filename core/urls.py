from django.urls import path

from . import views

urlpatterns = [
    path("", views.search, name="search"),
    path("cliente/<int:pk>/", views.dashboard, name="dashboard"),
    path("cliente/<int:pk>/informe/", views.report_router, name="report_router"),
    path("cliente/<int:pk>/informe/<str:kind>/", views.report_pdf, name="report_pdf"),
    path("cliente/<int:pk>/correo/", views.client_email_txt, name="client_email_txt"),
    path("cliente/<int:pk>/web/", views.client_site, name="client_site"),
    path("cliente/<int:pk>/actualizar/", views.refresh, name="refresh"),
    path("clientes/actualizar/", views.refresh_all, name="refresh_all"),
    path("cliente/<int:pk>/eliminar/", views.delete_client, name="delete_client"),
    path("cliente/<int:pk>/categoria/", views.set_category, name="set_category"),
]
