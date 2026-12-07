from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="home_appliances_index"),
    path("state/", views.state, name="home_appliances_state"),
    path("control/", views.control, name="home_appliances_control"),
]
