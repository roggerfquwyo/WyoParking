from django.urls import path
from . import views, api, editor_media
urlpatterns = [
 path("api/agent/connection-status/", api.agent_connection_status, name="agent_connection_status"),
 path("super-admin/processing/<int:user_id>/", views.processing_grant, name="processing_grant"),
 path("dashboard/processing/", views.processing_accept, name="processing_accept"),
 path("api/agent/revoke/", api.revoke_credential, name="revoke_credential"),
 path("world/", views.world_map, name="world_map"),
 path("api/world/", api.world_parking, name="api_world_parking"),
 path('', views.home, name='home'), path('register/', views.register, name='register'),
 path('login/', views.login_view, name='login'), path('logout/', views.logout_view, name='logout'),
 path('super-admin/', views.super_dashboard, name='super_dashboard'),
 path('super-admin/organization/<int:user_id>/<str:decision>/', views.organization_decision, name='organization_decision'),
 path('dashboard/', views.dashboard, name='dashboard'), path('parking/<int:parking_id>/', views.editor, name='editor'),
 path('explore/', views.explore, name='explore'), path('organization/<int:user_id>/', views.public_organization, name='public_organization'),
 path('api/places/search/', editor_media.search_places, name='places_search'),
 path('api/nearby/', api.nearby, name='api_nearby'), path('api/organization/<int:user_id>/lots/', api.public_org_lots, name='api_public_org_lots'), path('api/parking/<int:parking_id>/', api.parking_detail, name='api_parking_detail'),
 path('api/parking/save/', api.save_parking, name='api_save_parking'), path('api/parking/<int:parking_id>/delete/', api.delete_parking, name='api_delete_parking'),
 path('api/areas/<int:area_id>/delete/', api.delete_area, name='api_delete_area'),
 path('api/agent/credential/', api.agent_credential, name='agent_credential'),
 path('api/agent/snapshot/', api.agent_snapshot, name='agent_snapshot'), path('api/agent/events/', api.agent_events, name='agent_events'),
 path('api/agent/area/<int:area_id>/state/', api.agent_area_state, name='agent_area_state'),
]
