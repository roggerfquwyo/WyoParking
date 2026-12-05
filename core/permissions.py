from functools import wraps
from django.contrib import messages
from django.shortcuts import redirect

def org_admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated: return redirect('login')
        if not request.user.is_superuser and (not request.user.is_org_admin or request.user.registration_status != 'approved'):
            messages.error(request, 'Your organization account is not approved for this action.')
            return redirect('home')
        return view(request, *args, **kwargs)
    return wrapped
