from django.urls import path

from . import views

urlpatterns = [
    path("api/catalog/common", views.common_catalog_view, name="catalog_common"),
]
