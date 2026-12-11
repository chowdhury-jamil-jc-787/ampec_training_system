from datetime import timedelta
from hashlib import sha256
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model,login
from django.contrib.auth.forms import AuthenticationForm,PasswordChangeForm
from django.contrib.auth.views import PasswordResetConfirmView,PasswordResetCompleteView,LogoutView
from django.contrib.auth.decorators import login_required
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import render,redirect
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods
from .models import LoginBucket
from .services import queue_mail,audit

@transaction.atomic
def take_budget(kind,value,limit,minutes=15):
    key=salted_hmac('ampec-rate-'+kind,value[:300],secret=settings.SECRET_KEY,algorithm='sha256').hexdigest()
    now=timezone.now(); end=now+timedelta(minutes=minutes)
    bucket,_=LoginBucket.objects.get_or_create(key=key,defaults={'window_end':end})
    bucket=LoginBucket.objects.select_for_update().get(pk=bucket.pk)
    if bucket.window_end<=now: bucket.count=0;bucket.window_end=end
    if bucket.count>=limit: return False
    bucket.count+=1;bucket.save(update_fields=['count','window_end']);return True

def ip(request): return request.META.get('REMOTE_ADDR','unknown')

@require_http_methods(['GET','POST'])
def sign_in(request):
    if request.user.is_authenticated: return redirect('dashboard')
    data=request.POST.copy() if request.method=='POST' else None
    if data is not None: data['username']=data.get('username','').strip().lower()
    form=AuthenticationForm(request,data=data)
    next_url=request.POST.get('next',request.GET.get('next',''))
    if request.method=='POST':
        allowed=take_budget('login-ip',ip(request),120) and take_budget('login-user',data.get('username',''),10)
        if not allowed:
            return render(request,'registration/login.html',{'form':AuthenticationForm(request),'rate_limited':True,'next':next_url},status=429)
        if form.is_valid():
            user=form.get_user()
            # A deactivated linked employee cannot authenticate even if a superuser accidentally enables the auth row.
            if hasattr(user,'employee') and not user.employee.active and not user.is_superuser:
                form.add_error(None,'Unable to sign in with these credentials.')
            else:
                login(request,user);audit(user,'auth.login',user)
                if next_url and url_has_allowed_host_and_scheme(next_url,allowed_hosts={request.get_host()},require_https=request.is_secure()): return redirect(next_url)
                return redirect('dashboard')
    return render(request,'registration/login.html',{'form':form,'next':next_url})

@require_http_methods(['GET','POST'])
def forgot(request):
    if request.method=='POST':
        email=request.POST.get('email','').strip().lower()[:254]
        if take_budget('reset-ip',ip(request),30) and take_budget('reset-email',email,3):
            try: validate_email(email)
            except ValidationError: pass
            else:
                users=get_user_model().objects.filter(email__iexact=email,is_active=True).order_by('id')[:2]
                if len(users)==1 and users[0].has_usable_password():
                    user=users[0]
                    if not hasattr(user,'employee') or user.employee.active or user.is_superuser:
                        queue_mail('reset:'+str(user.pk)+':'+timezone.now().strftime('%Y%m%d%H%M%S%f'),email,'Reset your Ampec Learning password','',account_user_id=user.pk)
        messages.success(request,'If an eligible account exists, a password setup link will be sent.')
        return redirect('login')
    return render(request,'registration/forgot.html')

class ResetConfirm(PasswordResetConfirmView):
    template_name='registration/reset_confirm.html'
    success_url='/reset/done/'
    def post(self,request,*args,**kwargs):
        if not take_budget('reset-confirm',ip(request),60):
            return render(request,'429.html',status=429)
        return super().post(request,*args,**kwargs)

@login_required
@require_http_methods(['GET','POST'])
def password_change(request):
    form=PasswordChangeForm(request.user,request.POST if request.method=='POST' else None)
    if request.method=='POST' and form.is_valid():
        user=form.save();update_session_auth_hash(request,user);audit(user,'auth.password_changed',user);messages.success(request,'Password changed.');return redirect('dashboard')
    return render(request,'portal/form.html',{'title':'Change password','subtitle':'Choose a strong, unique password.','form':form,'submit_label':'Update password'})
