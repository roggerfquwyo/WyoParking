import hashlib, json, math, secrets
from django.core.validators import URLValidator
from django.core.exceptions import ValidationError
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from datetime import timedelta
from .models import User, ParkingLot, PolygonArea, AgentCredential, AgentHeartbeat
from .events import publish_org_update

def error(message,status=400): return JsonResponse({'error':message},status=status)
def lot_json(lot,include_camera=True):
    d={'id':lot.id,'name':lot.name,'latitude':lot.latitude,'longitude':lot.longitude,'top_left':[lot.top_left_lat,lot.top_left_lng] if lot.top_left_lat is not None and lot.top_left_lng is not None else None,'bottom_right':[lot.bottom_right_lat,lot.bottom_right_lng] if lot.bottom_right_lat is not None and lot.bottom_right_lng is not None else None,'areas':[], 'map_zoom':lot.map_zoom}
    if include_camera: d.update(camera_url=lot.camera_url, organization_id=lot.organization_id, organization_name=lot.organization.organization_name)
    for a in lot.areas.all(): d['areas'].append({'id':a.id,'label':a.label,'video_points':a.video_points,'map_points':a.map_points,'occupied':a.occupied})
    return d
def push_lot(lot,kind='configuration_changed'):
    publish_org_update(lot.organization_id, {'type':kind,'parking_lot_id':lot.id,'lot':lot_json(lot,False),'revision':lot.updated_at.isoformat()})

@login_required
@require_GET
def parking_detail(request,parking_id):
    lot=get_object_or_404(ParkingLot,pk=parking_id)
    if not request.user.is_superuser and lot.organization_id != request.user.id: return error('Forbidden',403)
    return JsonResponse(lot_json(lot))

@login_required
@require_POST
def save_parking(request):
    if not request.user.is_org_admin or request.user.registration_status!='approved': return error('Forbidden',403)
    try: data=json.loads(request.body)
    except (ValueError,TypeError): return error('Invalid JSON')
    lot_id=data.get('id')
    lot=get_object_or_404(ParkingLot,pk=lot_id,organization=request.user) if lot_id else ParkingLot(organization=request.user)
    lot.name=str(data.get('name','').strip())[:180]
    lot.camera_url=str(data.get('camera_url','').strip())
    if lot.camera_url:
        try: URLValidator(schemes=['http','https'])(lot.camera_url)
        except ValidationError: return error('Use an HTTP(S) camera stream or YouTube URL.')
    if 'map_zoom' in data:
        try:
            zoom=float(data['map_zoom'])
            if not math.isfinite(zoom) or not 0 <= zoom <= 28: raise ValueError()
            lot.map_zoom=zoom
        except (ValueError, TypeError): return error('Invalid map zoom.')
    if not lot.name: return error('Parking lot name is required.')
    # Optional coordinates are validated as numeric or null.
    for field in ['latitude','longitude','top_left_lat','top_left_lng','bottom_right_lat','bottom_right_lng']:
        val=data.get(field)
        try: setattr(lot,field,float(val) if val not in (None,'') else None)
        except (ValueError,TypeError): return error(f'Invalid coordinate: {field}')
    lot.save()
    areas=data.get('areas',[])
    if not isinstance(areas,list): return error('areas must be a list')
    seen=[]
    with transaction.atomic():
        for item in areas:
            try:
                aid=item.get('id')
                area=PolygonArea.objects.get(pk=aid,parking_lot=lot) if aid else PolygonArea(parking_lot=lot)
                area.label=str(item.get('label',''))[:120]
                area.video_points=item.get('video_points',[]); area.map_points=item.get('map_points',[])
                if not isinstance(area.video_points,list) or not isinstance(area.map_points,list): return error('Polygon coordinates must be lists.')
                area.save(); seen.append(area.id)
            except (PolygonArea.DoesNotExist,AttributeError,TypeError): return error('Invalid polygon area data.')
        # Explicit save is a full snapshot: omitted existing areas are removed on both canvases.
        lot.areas.exclude(id__in=seen).delete()
    lot.refresh_from_db(); push_lot(lot)
    return JsonResponse(lot_json(lot))

@login_required
@require_POST
def delete_parking(request,parking_id):
    lot=get_object_or_404(ParkingLot,pk=parking_id,organization=request.user)
    org_id=lot.organization_id; lot_id=lot.id; lot.delete()
    publish_org_update(org_id,{'type':'parking_removed','parking_lot_id':lot_id})
    return JsonResponse({'ok':True})

@login_required
@require_POST
def delete_area(request,area_id):
    area=get_object_or_404(PolygonArea,pk=area_id)
    if area.parking_lot.organization_id!=request.user.id and not request.user.is_superuser: return error('Forbidden',403)
    lot=area.parking_lot; area.delete(); push_lot(lot); return JsonResponse({'ok':True})

@require_GET
def nearby(request):
    try: lat=float(request.GET['lat']); lng=float(request.GET['lng'])
    except (KeyError,ValueError): return error('lat and lng are required')
    orgs=User.objects.filter(is_org_admin=True,registration_status='approved',is_active=True,parking_lots__latitude__isnull=False,parking_lots__longitude__isnull=False).distinct()
    results=[]
    for org in orgs:
        best=None
        for lot in org.parking_lots.all():
            if lot.latitude is None or lot.longitude is None: continue
            p1,p2=math.radians(lat),math.radians(lot.latitude); dp=math.radians(lot.latitude-lat); dl=math.radians(lot.longitude-lng)
            a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
            km=6371*2*math.atan2(math.sqrt(a),math.sqrt(max(0,1-a)))
            if best is None or km<best['distance_km']: best={'distance_km':round(km,2),'parking_lot_id':lot.id,'parking_lot_name':lot.name}
        if best: results.append({'organization_id':org.id,'organization_name':org.organization_name,**best})
    results.sort(key=lambda x:x['distance_km'])
    return JsonResponse({'organizations':results[:3]})

def approved_orgs():
    return User.objects.filter(is_org_admin=True, is_superuser=False, is_active=True, registration_status='approved')

def has_token(user):
    return AgentCredential.objects.filter(organization=user, revoked=False).exists()

@require_POST
@transaction.atomic
def agent_credential(request):
    if not request.user.is_authenticated: return error('Authentication required',401)
    user=User.objects.select_for_update().get(pk=request.user.pk)
    if not user.is_active or not (user.is_superuser or approved_orgs().filter(pk=user.pk).exists()): return error('Forbidden',403)
    if user.processing_accepted and not user.is_superuser: return error('Disable centralized processing before generating a token.',409)
    raw=secrets.token_urlsafe(36); digest=hashlib.sha256(raw.encode()).hexdigest()
    AgentCredential.objects.update_or_create(organization=user,defaults={'token_hash':digest,'revoked':False})
    return JsonResponse({'organization_id':user.id,'agent_token':raw,'warning':'Save this token now; it cannot be retrieved again.'})

@require_POST
@transaction.atomic
def revoke_credential(request):
    if not request.user.is_authenticated: return error('Authentication required',401)
    user=User.objects.select_for_update().get(pk=request.user.pk)
    AgentCredential.objects.filter(organization=user).update(revoked=True)
    return JsonResponse({'ok':True})

def agent_org(request):
    auth=request.headers.get('Authorization','')
    if not auth.startswith('Bearer '): return None
    digest=hashlib.sha256(auth[7:].encode()).hexdigest()
    cred=AgentCredential.objects.select_related('organization').filter(token_hash=digest,revoked=False,organization__is_active=True).first()
    if not cred: return None
    request.agent_credential = cred
    user=cred.organization
    if user.is_superuser: return user
    if user.is_org_admin and user.registration_status=='approved' and not user.processing_accepted: return user
    return None

def agent_scope(user):
    qs=approved_orgs()
    if user.is_superuser:
        return qs.filter(processing_granted=True,processing_accepted=True).exclude(agent_credential__revoked=False)
    return qs.filter(pk=user.pk,processing_accepted=False)

def record_agent_heartbeat(request, scope):
    credential = request.agent_credential
    now = timezone.now()
    ids = list(scope.values_list('pk', flat=True))
    if ids:
        AgentHeartbeat.objects.bulk_create([
            AgentHeartbeat(organization_id=pk, credential=credential,
                           token_hash=credential.token_hash, last_seen=now)
            for pk in ids
        ], update_conflicts=True, update_fields=['token_hash', 'last_seen'],
           unique_fields=['organization', 'credential'])


@login_required
@require_GET
def agent_connection_status(request):
    org = request.user
    if not approved_orgs().filter(pk=org.pk).exists():
        return error('Forbidden', 403)
    timeout = max(1, int(getattr(settings, 'AGENT_HEARTBEAT_TIMEOUT', 30)))
    recent = AgentHeartbeat.objects.filter(
        organization=org, last_seen__gte=timezone.now()-timedelta(seconds=timeout),
        credential__revoked=False, credential__organization__is_active=True,
        token_hash=F('credential__token_hash'))
    if org.processing_accepted:
        connected = org.processing_granted and not has_token(org) and recent.filter(
            credential__organization__is_superuser=True).exists()
    else:
        connected = recent.filter(credential__organization=org).exists()
    response = JsonResponse({'connected': bool(connected)})
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@require_GET
def agent_snapshot(request):
    org=agent_org(request)
    if not org: return error('Invalid or revoked agent token',401)
    scope=agent_scope(org)
    lots=ParkingLot.objects.filter(organization__in=scope).select_related('organization').prefetch_related('areas')
    record_agent_heartbeat(request, scope)
    return JsonResponse({'organization_id':None if org.is_superuser else org.id,'scope':'global' if org.is_superuser else 'organization','parking_lots':[lot_json(l,True) for l in lots]})

@csrf_exempt
@require_GET
def agent_events(request):
    """Agent-friendly change feed. Agent polls with ?since=<ISO timestamp>; client should back off 1-5 sec."""
    org=agent_org(request)
    if not org: return error('Invalid or revoked agent token',401)
    since=request.GET.get('since','')
    qs=ParkingLot.objects.filter(organization__in=agent_scope(org)).select_related("organization").prefetch_related('areas')
    changed=[]
    for lot in qs:
        # Return current full configuration. Client compares updated_at to its last cursor.
        stamp=lot.updated_at.isoformat()
        if not since or stamp>since: changed.append({'updated_at':stamp,'parking_lot':lot_json(lot,True)})
        for area in lot.areas.all():
            astamp=area.updated_at.isoformat()
            if not since or astamp>since: # Ensure polygon-only edits also cause an update.
                changed.append({'updated_at':astamp,'parking_lot':lot_json(lot,True)})
    removed=[]
    # Deletions are also announced over WebSockets. For a reliable external agent, use a durable outbox in production.
    latest=max([x['updated_at'] for x in changed],default=since)
    return JsonResponse({'changes':changed,'cursor':latest,'removed_parking_lot_ids':removed})

@csrf_exempt
@require_POST
def agent_area_state(request,area_id):
    org=agent_org(request)
    if not org: return error('Invalid or revoked agent token',401)
    try: data=json.loads(request.body); occupied=data['occupied']
    except (ValueError,KeyError,TypeError): return error('JSON body must include boolean occupied')
    if not isinstance(occupied,bool): return error('occupied must be a boolean')
    area=get_object_or_404(PolygonArea,pk=area_id,parking_lot__organization__in=agent_scope(org))
    area.occupied=occupied; area.save(update_fields=['occupied','updated_at'])
    # Send status-only update; both map/video clients update the same area ID.
    publish_org_update(area.parking_lot.organization_id,{'type':'area_status','parking_lot_id':area.parking_lot_id,'area_id':area.id,'occupied':area.occupied,'updated_at':area.updated_at.isoformat()})
    return JsonResponse({'id':area.id,'occupied':area.occupied,'updated_at':area.updated_at.isoformat()})

@require_GET
def public_org_lots(request,user_id):
    org=get_object_or_404(User,pk=user_id,is_org_admin=True,registration_status='approved',is_active=True)
    # Public response intentionally excludes camera URLs and private organization data.
    return JsonResponse({'parking_lots':[lot_json(l,False) for l in org.parking_lots.prefetch_related('areas').all()]})

@require_GET
def world_parking(request):
    orgs=User.objects.filter(is_org_admin=True,registration_status='approved',is_active=True).prefetch_related('parking_lots__areas')
    return JsonResponse({'organizations':[{'id':org.id,'name':org.organization_name,'lots':[lot_json(lot,False) for lot in org.parking_lots.all()]} for org in orgs]})
