from django.urls import path

from . import views

urlpatterns = [
    path("api/sync", views.sync_view, name="sync"),
]
