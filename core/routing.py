from django.urls import re_path
from .consumers import AreaStatusConsumer
websocket_urlpatterns = [re_path(r'ws/org/(?P<org_id>\d+)/$', AreaStatusConsumer.as_asgi())]
