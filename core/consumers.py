import json
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.db import database_sync_to_async
from .models import User
class AreaStatusConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.org_id=self.scope['url_route']['kwargs']['org_id']
        user=self.scope.get('user')
        allowed = user and user.is_authenticated and (user.is_superuser or (user.is_org_admin and str(user.id)==self.org_id and user.registration_status=='approved'))
        # Public users receive state updates only for approved organizations, never camera URLs.
        if not allowed and not await self.org_is_approved():
            await self.close(); return
        self.group_name=f'org_{self.org_id}'
        await self.channel_layer.group_add(self.group_name,self.channel_name)
        await self.accept()
    @database_sync_to_async
    def org_is_approved(self):
        return User.objects.filter(pk=self.org_id, registration_status='approved', is_org_admin=True).exists()
    async def disconnect(self, close_code):
        if hasattr(self,'group_name'): await self.channel_layer.group_discard(self.group_name,self.channel_name)
    async def area_status(self,event): await self.send_json(event['payload'])
