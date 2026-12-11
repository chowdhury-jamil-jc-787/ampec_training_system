from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from .models import Employee

ROLE_QA = 'QA Manager'
ROLE_TRAINER = 'Trainer'
ROLE_LEARNER = 'Employee'

def can(user, *permissions):
    return user.is_authenticated and user.is_active and (user.is_superuser or any(user.has_perm('portal.' + p) for p in permissions))

def manage(user): return can(user,'add_assignment','change_course','add_employee','change_competency')
def review(user): return can(user,'change_attempt','add_trainingrecord')
def see_records(user): return can(user,'view_trainingrecord')
def employee_for(user):
    if not user.is_authenticated: return None
    return Employee.objects.filter(user=user,active=True).first()

def require_perm(*permissions):
    def decorator(fn):
        @login_required
        @wraps(fn)
        def wrapped(request,*args,**kwargs):
            if not can(request.user,*permissions): raise PermissionDenied
            return fn(request,*args,**kwargs)
        return wrapped
    return decorator

def check_owner(user, assignment, allow_staff=True):
    if allow_staff and (can(user,'view_assignment','change_attempt','add_trainingrecord') or (assignment.status=='completed' and see_records(user))): return
    if not assignment.employee.active or assignment.employee.user_id != user.pk: raise PermissionDenied
