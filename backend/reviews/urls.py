from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health),
    path("status", views.status_view),
    path("import", views.import_reviews),
    path("export/labels.csv", views.export_labels_csv),
    path("insights", views.insights),
    path("reviews", views.reviews_list),
    path("ask", views.ask_insights),
]
