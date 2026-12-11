"""Profile and identity administration, never exposed through Django's stock admin."""
from io import BytesIO
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model,update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import Group,Permission
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.files.base import ContentFile
from django.db import transaction,IntegrityError
from django.db.models import Q,Count
from django.http import FileResponse,Http404
from django.shortcuts import get_object_or_404,redirect,render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET,require_POST,require_http_methods
from PIL import Image,ImageOps,UnidentifiedImageError
from .models import Employee,Profile
from .services import audit
from . import views as old


def superuser(request):
    if not request.user.is_superuser:raise PermissionDenied


class ProfileForm(forms.ModelForm):
    name=forms.CharField(max_length=200)
    avatar=forms.FileField(required=False,help_text='PNG, JPEG or WebP, maximum 5 MB. Images are resized and re-encoded to remove metadata.')
    clear_avatar=forms.BooleanField(required=False,label='Remove current avatar')
    class Meta:
        model=Profile;fields=['name','avatar','phone','birthday','blood_group'];widgets={'birthday':forms.DateInput(attrs={'type':'date'},format='%Y-%m-%d')}
    def clean_birthday(self):
        date=self.cleaned_data['birthday']
        if date and date>timezone.localdate():raise ValidationError('Birthday cannot be in the future.')
        return date
    def clean_avatar(self):
        f=self.cleaned_data.get('avatar')
        if not f:return None
        if f.size>5*1024*1024:raise ValidationError('Avatar exceeds 5 MB.')
        try:
            with Image.open(f) as im:
                if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>16000000:raise ValueError
                im=ImageOps.exif_transpose(im);im.thumbnail((512,512));im=im.convert('RGB');out=BytesIO();im.save(out,'JPEG',quality=85,optimize=True)
                return ContentFile(out.getvalue(),name='avatar.jpg')
        except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError) as exc:raise ValidationError('Choose a valid JPG, PNG or WebP image.') from exc
    def save(self,commit=True):
        p=super().save(commit=False)
        if self.cleaned_data.get('clear_avatar'):p.avatar=''
        if commit:p.save()
        return p


@login_required
@require_http_methods(['GET','POST'])
def profile(request):
    p=Profile.objects.filter(user=request.user).first() or Profile(user=request.user,name=request.user.get_full_name() or request.user.username)
    emp=Employee.objects.filter(user=request.user).first()
    if not p.pk and emp:p.name=emp.name
    form=ProfileForm(request.POST or None,request.FILES or None,instance=p,initial={'avatar':None})
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            user=get_user_model().objects.select_for_update().get(pk=request.user.pk)
            existing=Profile.objects.filter(user=user).first();path=existing.avatar.name if existing else '';storage=p.avatar.storage
            # Keep existing file unless a new avatar was supplied or removal was explicitly selected.
            p=form.save(commit=False);p.user=user
            if not form.cleaned_data.get('avatar') and not form.cleaned_data.get('clear_avatar'):p.avatar=path
            p.save();user.first_name=p.name[:150];user.last_name='';user.save(update_fields=['first_name','last_name'])
            Employee.objects.filter(user=user).update(name=p.name)
            if path and path!=p.avatar.name:transaction.on_commit(lambda:storage.delete(path))
            audit(user,'profile.updated',p)
        messages.success(request,'Profile updated.');return redirect('profile')
    return render(request,'v2/profile.html',{'title':'My profile','subtitle':'Manage your identity and personal information.','form':form,'profile':p})


@login_required
@require_GET
def avatar(request):
    p=Profile.objects.filter(user=request.user).first()
    if not p or not p.avatar:raise Http404
    try:return FileResponse(p.avatar.open('rb'),content_type='image/jpeg')
    except OSError:raise Http404


@login_required
@require_GET
def roles(request):
    superuser(request);qs=Group.objects.all();q=old.query(request)
    if q:qs=qs.filter(name__icontains=q)
    return old.table_page(request,qs.annotate(n=Count('permissions')),lambda g:old.row(old.cell(g.name,'strong'),old.cell(g.n),old.action('Configure',reverse('role_edit',args=[g.pk]))),'Roles & permissions','Custom permission centre. Create roles and manage exact access rights.',['Role','Permissions','Actions'],('Create role',reverse('role_new')),('Manage accounts',reverse('accounts')))


CAPABILITIES={
    'add_employee':('People','Manage employees and departments, import legacy records'),
    'change_course':('Courses','Author, edit and publish course revisions and exams'),
    'add_assignment':('Assignments','Assign, cancel and resend training'),
    'view_assignment':('Assignments','View all employee assignments'),
    'change_attempt':('Assessments','Review and grade written assessments'),
    'add_trainingrecord':('Assessments','Verify classroom and external training'),
    'view_trainingrecord':('Records','View training records, matrix and reports'),
    'change_competency':('Records','Manage competency requirements and verification'),
    'add_certificate':('Certificates','Manage employee certificates and issue signed certificates'),
    'view_outbox':('Operations','View and retry deliveries'),
    'view_auditlog':('Operations','View audit history'),
    'change_sitesetting':('Operations','Configure site settings and reminders'),
}

class RoleForm(forms.ModelForm):
    permissions=forms.ModelMultipleChoiceField(queryset=Permission.objects.filter(content_type__app_label='portal',codename__in=CAPABILITIES).select_related('content_type').order_by('content_type__model','codename'),required=False,widget=forms.CheckboxSelectMultiple)
    class Meta:model=Group;fields=['name','permissions']


@login_required
@require_http_methods(['GET','POST'])
def role_edit(request,pk=None):
    superuser(request);role=get_object_or_404(Group,pk=pk) if pk else Group();form=RoleForm(request.POST or None,instance=role)
    # Employee role intentionally has no staff privileges; custom staff roles are assigned explicitly.
    if pk and role.name=='Employee':
        form.fields['name'].disabled=True;form.fields['permissions'].disabled=True
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            role=form.save();audit(request.user,'role.saved',role)
        messages.success(request,'Role permissions saved.');return redirect('roles')
    groups={}
    selected={str(x) for x in (form['permissions'].value() or [])}
    for perm in form.fields['permissions'].queryset:
        category,label=CAPABILITIES[perm.codename]
        groups.setdefault(category,[]).append({'id':perm.pk,'name':label,'checked':str(perm.pk) in selected})
    return render(request,'v2/role.html',{'title':'Edit role' if pk else 'Create role','subtitle':'Grant only the permissions this role requires.','form':form,'role':role,'permission_groups':groups,'locked':bool(pk and role.name=='Employee')})


@login_required
@require_GET
def accounts(request):
    superuser(request);qs=get_user_model().objects.all().prefetch_related('groups');q=old.query(request)
    if q:qs=qs.filter(Q(username__icontains=q)|Q(email__icontains=q))
    return old.table_page(request,qs,lambda u:old.row(old.cell(u.username,'strong'),old.cell(u.email),old.cell('Super administrator' if u.is_superuser else ', '.join(g.name for g in u.groups.all()) or 'No roles'),old.status('active' if u.is_active else 'inactive'),old.action('Configure',reverse('account_edit',args=[u.pk]))),'User accounts','Manage user role membership; employee logins are created in Employees.',['Login','Email','Roles','Status','Actions'],('Add employee account',reverse('employee_new')),('Roles',reverse('roles')))


@login_required
@require_http_methods(['GET','POST'])
def account_edit(request,pk):
    superuser(request);user=get_object_or_404(get_user_model(),pk=pk)
    if user.is_superuser:raise PermissionDenied
    class AccountForm(forms.Form):
        groups=forms.ModelMultipleChoiceField(queryset=Group.objects.order_by('name'),required=False,widget=forms.CheckboxSelectMultiple)
        active=forms.BooleanField(required=False)
    form=AccountForm(request.POST or None,initial={'groups':user.groups.all(),'active':user.is_active})
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            user=get_user_model().objects.select_for_update().get(pk=pk)
            if user.is_superuser or user.pk==request.user.pk:raise PermissionDenied
            user.groups.set(form.cleaned_data['groups']);user.is_active=form.cleaned_data['active'];user.is_staff=False;user.user_permissions.clear();user.save(update_fields=['is_active','is_staff']);Employee.objects.filter(user=user).update(active=user.is_active);audit(request.user,'account.roles_updated',user)
        messages.success(request,'Account access updated.');return redirect('accounts')
    return old.form_page(request,form,'Manage account access',user.username,'accounts')
