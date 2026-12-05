from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from .forms import RegistrationForm, EmailLoginForm
from .models import User, ParkingLot, AgentCredential, AgentHeartbeat
from django.db import transaction
from .api import has_token
from .permissions import org_admin_required

def home(request):
    if request.user.is_authenticated and request.user.is_superuser: return redirect('super_dashboard')
    if request.user.is_authenticated and request.user.is_org_admin: return redirect('dashboard')
    return redirect('explore')

def register(request):
    form=RegistrationForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        form.save(); return render(request,'core/registration_done.html')
    return render(request,'core/register.html',{'form':form})

def login_view(request):
    form=EmailLoginForm(request, data=request.POST or None)
    if request.method=='POST' and form.is_valid():
        user=form.get_user()
        # Superusers are platform administrators, not organizations: never apply
        # organization approval checks to them.
        if user.is_superuser:
            if not user.is_active:
                form.add_error(None, 'This superuser account is inactive. Enable it in Django admin or the database.')
            else:
                login(request, user)
                return redirect('super_dashboard')
        elif user.registration_status != 'approved' or not user.is_active or not user.is_org_admin:
            form.add_error(None, 'Your organization has not been approved yet, or access is disabled.')
        else:
            login(request, user)
            return redirect('dashboard')
    return render(request,'core/login.html',{'form':form})

def logout_view(request): logout(request); return redirect('explore')

@user_passes_test(lambda u:u.is_superuser, login_url='login')
def super_dashboard(request):
    users=User.objects.filter(is_superuser=False).order_by('registration_status','organization_name')
    return render(request,'core/super_dashboard.html',{'organizations':users,'has_token':has_token(request.user)})

@user_passes_test(lambda u:u.is_superuser, login_url='login')
@require_POST
def organization_decision(request,user_id,decision):
    org=get_object_or_404(User,pk=user_id,is_superuser=False)
    if decision=='approve':
        org.registration_status='approved'; org.is_org_admin=True; org.is_active=True
        # Keep the password chosen during registration; approval activates the account.
        org.save()
        messages.success(request,'Organization approved. The organization can now sign in with the password chosen during registration.')
    elif decision=='deny': org.registration_status='denied'; org.is_active=False; org.save(); messages.success(request,'Registration denied.')
    elif decision=='remove': org.delete(); messages.success(request,'Organization removed.')
    else: messages.error(request,'Unknown action.')
    return redirect('super_dashboard')

@org_admin_required
def dashboard(request):
    lots=request.user.parking_lots.all()
    return render(request,'core/dashboard.html',{'parking_lots':lots,'has_token':has_token(request.user)})

@org_admin_required
def editor(request,parking_id):
    lot=get_object_or_404(ParkingLot,pk=parking_id,organization=request.user)
    return render(request,'core/editor.html',{'parking_lot':lot})

def explore(request): return render(request,'core/explore.html')

def public_organization(request,user_id):
    org=get_object_or_404(User,pk=user_id,is_org_admin=True,registration_status='approved',is_active=True)
    return render(request,'core/public_organization.html',{'organization':org})

def world_map(request): return render(request,'core/world_map.html')

@user_passes_test(lambda u:u.is_superuser and u.is_active, login_url='login')
@require_POST
@transaction.atomic
def processing_grant(request,user_id):
    org=get_object_or_404(User.objects.select_for_update(),pk=user_id,is_superuser=False)
    org.processing_granted=request.POST.get('enabled')=='1'
    if not org.processing_granted: org.processing_accepted=False
    org.save(update_fields=['processing_granted','processing_accepted'])
    if not org.processing_granted:
        AgentHeartbeat.objects.filter(organization=org, credential__organization__is_superuser=True).delete()
    return redirect('super_dashboard')

@org_admin_required
@require_POST
@transaction.atomic
def processing_accept(request):
    org=get_object_or_404(User.objects.select_for_update(),pk=request.user.pk,is_superuser=False,is_org_admin=True,is_active=True,registration_status='approved')
    enabled=request.POST.get('enabled')=='1'
    if enabled and (not org.processing_granted or has_token(org)):
        messages.error(request,'Processing must be granted and your local token revoked before opting in.')
    else:
        if org.processing_accepted != enabled:
            AgentHeartbeat.objects.filter(organization=org).delete()
        org.processing_accepted=enabled
        org.save(update_fields=['processing_accepted'])
    return redirect('dashboard')
