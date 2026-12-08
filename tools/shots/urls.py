from django.urls import include, path

urlpatterns = [path("home_appliances/", include("home_appliances.urls"))]
