from django.urls import path

from . import views

app_name = "directory"

urlpatterns = [
    path("", views.month_all, name="month_all"),
    path("fleet/", views.fleet, name="fleet"),
    path("companies/new/", views.company_edit, name="company_new"),
    path("companies/<int:pk>/", views.company_detail, name="company_detail"),
    path("companies/<int:pk>/edit/", views.company_edit, name="company_edit"),
    path("companies/<int:pk>/month/", views.company_month, name="company_month"),
    path("companies/<int:pk>/voyages/new/", views.voyage_create, name="voyage_create"),
    path("companies/<int:pk>/notes/new/", views.note_create, name="note_create"),
    path("notes/<int:pk>/delete/", views.note_delete, name="note_delete"),
    path("voyages/<int:pk>/row/", views.voyage_row, name="voyage_row"),
    path("voyages/<int:pk>/edit/", views.voyage_edit, name="voyage_edit"),
    path("voyages/<int:pk>/delete/", views.voyage_delete, name="voyage_delete"),
    path("vessels/new/", views.vessel_edit, name="vessel_new"),
    path("vessels/<int:pk>/", views.vessel_detail, name="vessel_detail"),
    path("vessels/<int:pk>/edit/", views.vessel_edit, name="vessel_edit"),
    path("vessels/<int:pk>/delete/", views.vessel_delete, name="vessel_delete"),
    path("export/", views.export_month, name="export"),
    path("import/", views.import_upload, name="import_upload"),
    path("import/<int:pk>/", views.import_preview, name="import_preview"),
    path("import/<int:pk>/apply/", views.import_apply, name="import_apply"),
    path("import/<int:pk>/result/", views.import_result, name="import_result"),
]
