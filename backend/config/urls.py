from django.urls import path

from routing import views

urlpatterns = [
    path("", views.map_page, name="map"),
    path("api/route/", views.route_api, name="route"),
    path("api/health/", views.health, name="health"),
]
