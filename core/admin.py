from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User, ParkingLot, PolygonArea, AgentCredential
@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('email','organization_name','registration_status','is_org_admin','is_staff')
    list_filter = ('registration_status','is_org_admin','is_staff')
    fieldsets = UserAdmin.fieldsets + (('Organization', {'fields': ('organization_name','organization_description','registration_status','is_org_admin')}),)
    add_fieldsets = UserAdmin.add_fieldsets + (('Organization', {'fields': ('email','organization_name','organization_description','registration_status','is_org_admin')}),)
class PolygonInline(admin.TabularInline): model = PolygonArea; extra = 0
@admin.register(ParkingLot)
class ParkingLotAdmin(admin.ModelAdmin): list_display = ('name','organization','camera_url'); inlines = [PolygonInline]
admin.site.register(AgentCredential)
