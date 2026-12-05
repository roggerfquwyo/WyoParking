from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

def publish_org_update(org_id, payload):
    layer=get_channel_layer()
    async_to_sync(layer.group_send)(f'org_{org_id}', {'type':'area.status','payload':payload})
