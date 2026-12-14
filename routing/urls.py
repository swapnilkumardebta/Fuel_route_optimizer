from django.urls import path

from routing.views import OptimizeRouteView

urlpatterns = [
    path('optimize-route/', OptimizeRouteView.as_view(), name='optimize-route'),
]

