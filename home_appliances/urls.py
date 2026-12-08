from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="home_appliances_index"),
    path("a/<str:key>/", views.detail, name="home_appliances_detail"),
    path("a/<str:key>/changes", views.changes, name="home_appliances_changes"),
    path("a/<str:key>/details", views.details, name="home_appliances_details"),
    path("a/<str:key>/chart", views.chart, name="home_appliances_chart"),
    path("api/rev", views.rev, name="home_appliances_rev"),
    path("api/action", views.action, name="home_appliances_action"),
]
