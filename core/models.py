import uuid
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.core.validators import URLValidator

class User(AbstractUser):
    email = models.EmailField(unique=True)
    organization_name = models.CharField(max_length=180, blank=True)
    organization_description = models.TextField(blank=True)
    registration_status = models.CharField(max_length=12, choices=[('pending','Pending'),('approved','Approved'),('denied','Denied')], default='pending')
    is_org_admin = models.BooleanField(default=False)
    processing_granted = models.BooleanField(default=False)
    processing_accepted = models.BooleanField(default=False)
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

class ParkingLot(models.Model):
    organization = models.ForeignKey(User, on_delete=models.CASCADE, related_name='parking_lots', limit_choices_to={'is_org_admin': True})
    name = models.CharField(max_length=180)
    camera_url = models.URLField(max_length=1000, blank=True, validators=[URLValidator(schemes=["http", "https"])], help_text='Camera stream URL; do not expose credentials publicly.')
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    # Map rectangle corners (latitude, longitude); can be refined by the editor.
    top_left_lat = models.FloatField(null=True, blank=True)
    top_left_lng = models.FloatField(null=True, blank=True)
    bottom_right_lat = models.FloatField(null=True, blank=True)
    bottom_right_lng = models.FloatField(null=True, blank=True)
    map_zoom = models.FloatField(null=True, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta: ordering = ['sort_order','id']
    def __str__(self): return f'{self.organization.organization_name}: {self.name}'

class PolygonArea(models.Model):
    parking_lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name='areas')
    # Video points are normalized 0..1 coordinates; map points are [lat, lng] pairs.
    video_points = models.JSONField(default=list)
    map_points = models.JSONField(default=list)
    occupied = models.BooleanField(default=False)  # False => green/available; True => red/occupied
    label = models.CharField(max_length=120, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self): return self.label or f'Area {self.pk or "new"}'

class AgentCredential(models.Model):
    """One revocable random bearer token per organization for trusted Python agents."""
    organization = models.OneToOneField(User, on_delete=models.CASCADE, related_name='agent_credential')
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    revoked = models.BooleanField(default=False)


class AgentHeartbeat(models.Model):
    organization = models.ForeignKey(User, on_delete=models.CASCADE, related_name='agent_heartbeats')
    credential = models.ForeignKey(AgentCredential, on_delete=models.CASCADE)
    token_hash = models.CharField(max_length=64)
    last_seen = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['organization', 'credential'], name='unique_org_agent_heartbeat')]
