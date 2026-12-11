from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction,IntegrityError
from django.db.models import Q,Count,Max
from django.shortcuts import render,redirect,get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST,require_http_methods,require_GET
from django.http import Http404,HttpResponse
from .models import (Department, Employee, Course, Revision, Material, Question, Assignment, Attempt, TrainingRecord, Evidence, Competency, Certificate, LegacyRecord, AuditLog, Outbox, ExportJob, SiteSetting)
from .forms import (EmployeeForm, DepartmentForm, CourseForm, RevisionForm, MaterialForm, QuestionForm, AssignForm, EvidenceForm, CompetencyForm, CertificateForm, SettingForm, ImportForm)
from .permissions import can,manage,review,see_records,employee_for,require_perm,check_owner
from .services import audit,assign_one,provision_employee,start,acknowledge,finish_self,submit_quiz,grade_attempt,complete_locked,cancel_assignment,invite,OPEN
from .files import inspect_file,private_response
from .imports import parse_legacy,apply_legacy
from .reporting import record_query

PAGE=24

def error_text(exc): return ' '.join(exc.messages) if isinstance(exc,ValidationError) else 'Unable to save this change. Check for duplicates or retry.'
def cell(text,kind='',url=''): return {'text':str(text) if text is not None else '—','kind':kind,'url':url}
def row(*cells): return list(cells)
def action(text,url): return cell(text,'action',url)
def status(s,label=None): return cell(label or s.replace('_',' ').title(),'status '+s)
def display_date(d): return d.strftime('%d %b %Y') if d else '—'
def dt(d): return display_date(timezone.localtime(d).date()) if d else '—'
def query(request): return request.GET.get('q','').strip()[:150]

def paginate(request,qs,mapper):
    cursor=request.GET.get('cursor','')
    if cursor:
        if not cursor.isdigit() or len(cursor)>19: raise Http404
        qs=qs.filter(pk__lt=int(cursor))
    items=list(qs.order_by('-pk')[:PAGE+1]);more=len(items)>PAGE;items=items[:PAGE]
    from .deletion import add_action
    return [add_action(request,x,mapper(x)) for x in items],items[-1].pk if more else None

def next_link(request,cursor):
    if not cursor: return None
    q=request.GET.copy();q.pop('partial',None);q['cursor']=str(cursor)
    return request.path+'?'+q.urlencode()

def table_page(request,qs,mapper,title,subtitle,headers,primary=None,secondary=None,filters=None):
    rows,next_cursor=paginate(request,qs,mapper)
    from .deletion import ROUTE_KINDS,permitted
    if request.resolver_match and request.resolver_match.url_name in ROUTE_KINDS and permitted(request.user,ROUTE_KINDS[request.resolver_match.url_name]): headers=list(headers)+['Delete']
    context={'title':title,'subtitle':subtitle,'headers':headers,'rows':rows,'next_cursor':next_cursor,'next_url':next_link(request,next_cursor),'q':query(request),'primary':primary,'secondary':secondary,'filters':filters or []}
    return render(request,'portal/rows.html' if request.GET.get('partial')=='1' else 'portal/table.html',context)

def form_page(request,form,title,subtitle='',back='dashboard',submit='Save changes',extra=None):
    return render(request,'portal/form.html',{'form':form,'title':title,'subtitle':subtitle,'back':reverse(back) if back else None,'submit_label':submit,**(extra or {})})

@login_required
@require_GET
def dashboard(request):
    u=request.user;employee=employee_for(u);staff=can(u,'view_assignment','add_assignment','change_attempt','add_trainingrecord')
    qs=Assignment.objects.all() if staff else Assignment.objects.filter(employee=employee) if employee else Assignment.objects.none()
    from django.core.cache import cache
    today=timezone.localdate();stats=cache.get('staff_dashboard_v2') if staff else None
    if stats is None:
        counts=qs.aggregate(total=Count('pk'),complete=Count('pk',filter=Q(status='completed')),pending=Count('pk',filter=Q(status__in=OPEN)),overdue=Count('pk',filter=Q(status__in=OPEN,due__lt=today)),review=Count('pk',filter=Q(status='review')))
        departments=[]
        if staff:
            for d in qs.values('employee__department__name').annotate(total=Count('pk'),done=Count('pk',filter=Q(status='completed'))).order_by('-total')[:6]:
                departments.append({'name':d['employee__department__name'] or 'Unassigned','total':d['total'],'done':d['done'],'pct':round(100*d['done']/max(1,d['total']))})
        stats={'counts':counts,'departments':departments,'employee_count':Employee.objects.filter(active=True).count() if staff else 0,'course_count':Revision.objects.filter(status='published',course__archived=False).values('course_id').distinct().count() if staff else 0}
        if staff:cache.set('staff_dashboard_v2',stats,15)
    counts=stats['counts'];percent=round(counts['complete']*100/max(1,counts['total']))
    recent=qs.select_related('employee','revision__course').order_by('-pk')[:6]
    upcoming=qs.filter(status__in=OPEN).select_related('employee','revision__course').order_by('due','pk')[:4]
    name=employee.name.split()[0] if employee else u.first_name or u.username.split('@')[0]
    return render(request,'portal/dashboard.html',{'title':'Overview','name':name,'staff_view':staff,'counts':counts,'percent':percent,'recent':recent,'upcoming':upcoming,'departments':stats['departments'],'employee_count':stats['employee_count'],'course_count':stats['course_count']})

@require_perm('add_employee')
@require_GET
def employees(request):
    qs=Employee.objects.select_related('department','user');q=query(request)
    if q: qs=qs.filter(Q(name__icontains=q)|Q(code__icontains=q)|Q(email__icontains=q)|Q(department__name__icontains=q))
    state=request.GET.get('state','')
    if state in ('active','inactive'): qs=qs.filter(active=state=='active')
    return table_page(request,qs,lambda e:row(cell(e.code),cell(e.name,'strong'),cell(e.email or 'Not set'),cell(e.department or '—'),status('active' if e.active else 'inactive','Active' if e.active else 'Inactive'),cell('Linked' if e.user_id else 'No login'),action('Manage',reverse('employee_edit',args=[e.pk]))),'Employees','Manage employee identities, departments and access.',['Code','Employee','Email','Department','Status','Account','Actions'],('Add employee',reverse('employee_new')),('Import workbook',reverse('legacy_import')),[{'name':'state','label':'Employment status','value':state,'options':[('','All statuses'),('active','Active'),('inactive','Inactive')]}])

@require_perm('add_employee')
@require_http_methods(['GET','POST'])
def employee_edit(request,pk=None):
    e=get_object_or_404(Employee,pk=pk) if pk else Employee()
    if e.user_id and (e.user.is_superuser or e.user.is_staff or e.user.groups.exclude(name='Employee').exists() or e.user.user_permissions.exists()) and not request.user.is_superuser: raise PermissionDenied
    form=EmployeeForm(request.POST or None,instance=e)
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                if pk:
                    existing=Employee.objects.select_for_update().get(pk=pk)
                    if existing.code!=form.cleaned_data['code'] and (existing.user_id or existing.assignments.exists() or existing.legacy_records.exists()): raise ValidationError('Employee code cannot change after login or training history is linked.')
                obj=form.save()
                if obj.user_id:
                    if obj.user.is_superuser and not obj.active: raise ValidationError('A super administrator cannot be deactivated here.')
                    obj.user.is_active=obj.active;obj.user.save(update_fields=['is_active'])
                if form.cleaned_data['access_mode']!='none': provision_employee(obj,request.user,form.cleaned_data['access_mode'],form.cleaned_data.get('password'))
                audit(request.user,'employee.saved',obj,active=obj.active)
            messages.success(request,'Employee saved.');return redirect('employees')
        except (ValidationError,IntegrityError) as ex: form.add_error(None,error_text(ex))
    return form_page(request,form,'Manage employee' if pk else 'Add employee','Login access is optional; historical employee records remain available.','employees',extra={'employee':e if pk else None})

@require_perm('add_employee')
@require_GET
def departments(request):
    qs=Department.objects.annotate(members=Count('employee'));q=query(request)
    if q: qs=qs.filter(name__icontains=q)
    return table_page(request,qs,lambda d:row(cell(d.name,'strong'),cell(d.members),status('active' if d.active else 'inactive'),action('Manage',reverse('department_edit',args=[d.pk]))),'Departments','Organise your workforce.',['Department','Employees','Status','Actions'],('Add department',reverse('department_new')))

@require_perm('add_employee')
@require_http_methods(['GET','POST'])
def department_edit(request,pk=None):
    obj=get_object_or_404(Department,pk=pk) if pk else Department();form=DepartmentForm(request.POST or None,instance=obj)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic(): obj=form.save();audit(request.user,'department.saved',obj)
        messages.success(request,'Department saved.');return redirect('departments')
    return form_page(request,form,'Department','Create or update an organisational unit.','departments')

@require_perm('change_course')
@require_GET
def library(request):
    qs=Course.objects.annotate(revision_count=Count('revisions'));q=query(request)
    if q: qs=qs.filter(Q(title__icontains=q)|Q(code__icontains=q)|Q(category__icontains=q))
    state=request.GET.get('state','current')
    if state=='current': qs=qs.filter(archived=False)
    elif state=='archived':qs=qs.filter(archived=True)
    return table_page(request,qs,lambda c:row(cell(c.code),cell(c.title,'strong'),cell(c.category),cell(c.revision_count),status('inactive' if c.archived else 'active','Archived' if c.archived else 'Current'),action('Open',reverse('course_detail',args=[c.pk]))),'Training library','Create controlled training content and publish approved revisions.',['Code','Training course','Category','Revisions','Status','Actions'],('Create course',reverse('course_new')),filters=[{'name':'state','label':'Library status','value':state,'options':[('current','Current'),('archived','Archived'),('all','All')]}])

@require_perm('change_course')
@require_http_methods(['GET','POST'])
def course_new(request):
    form=CourseForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic(): c=form.save();audit(request.user,'course.created',c)
        messages.success(request,'Course created. Add its first revision, PDF chapters and assessments.');return redirect('course_detail',c.pk)
    return form_page(request,form,'Create training course','Start with a unique document or course code.','library','Create course')

@require_perm('change_course')
@require_GET
def course_detail(request,pk):
    c=get_object_or_404(Course,pk=pk);qs=c.revisions.annotate(material_count=Count('materials',distinct=True),question_count=Count('questions',distinct=True)); rows,next_cursor=paginate(request,qs,lambda r:row(cell(r.number,'strong'),cell(display_date(r.release_date)),cell(r.get_method_display()),cell(r.material_count),cell(r.question_count),status(r.status),action('Open',reverse('revision_detail',args=[r.pk]))))
    ctx={'title':c.title,'course':c,'headers':['Revision','Release date','Method','Materials','Questions','Status','Actions']+(['Delete'] if request.user.is_superuser else []),'rows':rows,'next_cursor':next_cursor,'next_url':next_link(request,next_cursor),'subtitle':c.code+' · '+c.category}
    return render(request,'portal/rows.html' if request.GET.get('partial')=='1' else 'portal/course.html',ctx)

@require_perm('change_course')
@require_POST
def course_archive(request,pk):
    with transaction.atomic():
        c=get_object_or_404(Course.objects.select_for_update(),pk=pk);c.archived=not c.archived;c.save(update_fields=['archived']);audit(request.user,'course.archive_changed',c,archived=c.archived)
    return redirect('course_detail',pk)

@require_perm('change_course')
@require_http_methods(['GET','POST'])
def revision_edit(request,course_pk=None,pk=None):
    r=get_object_or_404(Revision.objects.select_related('course'),pk=pk) if pk else Revision(course=get_object_or_404(Course,pk=course_pk))
    if r.status!='draft' or r.course.archived: raise PermissionDenied
    form=RevisionForm(request.POST or None,instance=r)
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                if pk and Revision.objects.select_for_update().get(pk=pk).status!='draft': raise ValidationError('Revision is no longer editable.')
                r=form.save(commit=False);r.method='chapters';r.save();audit(request.user,'revision.saved',r)
            messages.success(request,'Revision saved. Add material and questions before publishing.');return redirect('revision_detail',r.pk)
        except (ValidationError,IntegrityError) as ex: form.add_error(None,error_text(ex))
    return form_page(request,form,'Edit draft revision' if pk else 'New revision',r.course.title,'library','Save draft')

@require_perm('change_course')
@require_GET
def revision_detail(request,pk):
    r=get_object_or_404(Revision.objects.select_related('course'),pk=pk)
    return render(request,'portal/revision.html',{'title':r.course.title,'subtitle':'Revision '+r.number,'revision':r,'materials':r.materials.order_by('id')[:100],'questions':r.questions.all()[:200]})

@require_perm('change_course')
@require_http_methods(['GET','POST'])
def material_add(request,pk):
    r=get_object_or_404(Revision.objects.select_related('course'),pk=pk)
    if r.status!='draft': raise PermissionDenied
    form=MaterialForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            info=inspect_file(form.cleaned_data['file'])
            with transaction.atomic():
                r=Revision.objects.select_for_update().get(pk=pk)
                if r.status!='draft' or r.materials.count()>=100: raise ValidationError('Revision is locked or material limit reached.')
                m=Material.objects.create(revision=r,title=form.cleaned_data['title'],file=form.cleaned_data['file'],**info);audit(request.user,'material.added',m,sha256=m.sha256)
            messages.success(request,'Material added.');return redirect('revision_detail',pk)
        except ValidationError as ex: form.add_error('file',error_text(ex))
    return form_page(request,form,'Add training material',r.course.title,'library','Upload material')

@require_perm('change_course')
@require_POST
def material_remove(request,pk):
    with transaction.atomic():
        m=get_object_or_404(Material,pk=pk);r=Revision.objects.select_for_update().get(pk=m.revision_id)
        for ch in m.chapters.all():
            if r.status!='draft':raise PermissionDenied
            path=ch.file.name;store=ch.file.storage;ch.delete();transaction.on_commit(lambda path=path,store=store:store.delete(path))
        if r.status!='draft': raise PermissionDenied
        path=m.file.name;store=m.file.storage;audit(request.user,'material.removed',m,sha256=m.sha256);m.delete();transaction.on_commit(lambda:store.delete(path))
    return redirect('revision_detail',r.pk)

@require_perm('change_course')
@require_http_methods(['GET','POST'])
def question_edit(request,revision_pk=None,pk=None):
    q=get_object_or_404(Question,pk=pk) if pk else Question(revision=get_object_or_404(Revision,pk=revision_pk));r=q.revision
    if r.status!='draft': raise PermissionDenied
    form=QuestionForm(request.POST or None,instance=q)
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                locked=Revision.objects.select_for_update().get(pk=r.pk)
                if locked.status!='draft' or (not pk and locked.questions.count()>=200): raise ValidationError('Revision is locked or question limit reached.')
                obj=form.save();audit(request.user,'question.saved',obj)
            return redirect('revision_detail',r.pk)
        except ValidationError as ex: form.add_error(None,error_text(ex))
    return form_page(request,form,'Edit assessment question' if pk else 'Add assessment question','Correct answers are only visible to authorised course managers.','library')

@require_perm('change_course')
@require_POST
def question_remove(request,pk):
    with transaction.atomic():
        q=get_object_or_404(Question,pk=pk);r=Revision.objects.select_for_update().get(pk=q.revision_id)
        if r.status!='draft': raise PermissionDenied
        audit(request.user,'question.removed',q);q.delete()
    return redirect('chapter_admin',q.chapter_id) if q.chapter_id else redirect('revision_detail',r.pk)

@require_perm('change_course')
@require_POST
def publish(request,pk):
    try:
        with transaction.atomic():
            r=get_object_or_404(Revision.objects.select_for_update().select_related('course'),pk=pk)
            if r.status!='draft' or r.course.archived: raise ValidationError('Only a current draft can be published.')
            if not r.materials.exists(): raise ValidationError('Add at least one training material.')
            if r.needs_quiz and not r.questions.exists(): raise ValidationError('Add assessment questions before publishing.')
            r.status='published';r.published_at=timezone.now();r.save(update_fields=['status','published_at']);audit(request.user,'revision.published',r)
        messages.success(request,'Revision published and locked. Assign it to employees. Existing revisions and records remain unchanged.')
    except ValidationError as ex: messages.error(request,error_text(ex))
    return redirect('revision_detail',pk)

@require_perm('change_course')
@require_POST
def retire(request,pk):
    with transaction.atomic():
        r=get_object_or_404(Revision.objects.select_for_update(),pk=pk)
        if r.status!='published': raise PermissionDenied
        r.status='retired';r.save(update_fields=['status']);audit(request.user,'revision.retired',r)
    messages.success(request,'Revision retired. Existing assignments remain accessible.');return redirect('revision_detail',pk)

@require_perm('view_assignment','add_assignment','change_attempt','add_trainingrecord')
@require_GET
def assignments(request):
    qs=Assignment.objects.select_related('employee','revision__course');q=query(request);state=request.GET.get('state','')
    if q: qs=qs.filter(Q(employee__name__icontains=q)|Q(employee__code__icontains=q)|Q(revision__course__title__icontains=q))
    if state=='overdue': qs=qs.filter(status__in=OPEN,due__lt=timezone.localdate())
    elif state in dict(Assignment.STATES):qs=qs.filter(status=state)
    return table_page(request,qs,lambda a:row(cell(a.employee.name,'strong'),cell(a.revision.course.title),cell(a.revision.number),cell(display_date(a.due)),cell(a.required_level),status('overdue' if a.overdue else a.status,'Overdue' if a.overdue else a.get_status_display()),action('Open',reverse('learn',args=[a.pk]))),'Assignments','Track all assigned training and assessment progress.',['Employee','Training','Revision','Due date','Level','Status','Actions'],('Assign training',reverse('assign_new')) if can(request.user,'add_assignment') else None,filters=[{'name':'state','label':'Assignment status','value':state,'options':[('','All statuses')]+Assignment.STATES+[('overdue','Overdue')]}])

@require_perm('add_assignment')
@require_http_methods(['GET','POST'])
def assign_new(request):
    form=AssignForm(request.POST or None,initial={'revision':request.GET.get('revision')})
    if request.method=='POST' and form.is_valid():
        d=form.cleaned_data;qs=Employee.objects.filter(active=True)
        if d['target']=='selected':
            qs=qs.filter(code__in=d['codes']);found=set(qs.values_list('code',flat=True));missing=set(d['codes'])-found
            if missing: form.add_error('employee_codes','Unknown or inactive code(s): '+', '.join(sorted(missing)[:10]));return form_page(request,form,'Assign training','Select a published revision and eligible employees.','assignments','Create assignments')
        elif d['target']=='department': qs=qs.filter(department=d['department'])
        ids=list(qs.values_list('pk',flat=True)[:1001]);count=0
        if len(ids)>1000: form.add_error(None,'Limit is 1000 employees per operation. Assign smaller groups.');return form_page(request,form,'Assign training','Select a published revision and eligible employees.','assignments','Create assignments')
        try:
            with transaction.atomic():
                for eid in ids: count+=bool(assign_one(eid,d['revision'].pk,request.user,d['due'],d['priority'],d['required_level'],d['instructions'],d['repeat'],d['send_email']))
            messages.success(request,f'{count} new assignments created; {len(ids)-count} duplicates or ineligible employees skipped. Invitations queued only for linked accounts with email.');return redirect('assignments')
        except (ValidationError,IntegrityError) as ex:form.add_error(None,error_text(ex))
    return form_page(request,form,'Assign training','Choose a published revision, audience and deadline.','assignments','Create assignments')

@login_required
@require_GET
def my_training(request):
    e=employee_for(request.user);qs=Assignment.objects.filter(employee=e).select_related('revision__course') if e else Assignment.objects.none();q=query(request);state=request.GET.get('state','')
    if q:qs=qs.filter(revision__course__title__icontains=q)
    if state in dict(Assignment.STATES):qs=qs.filter(status=state)
    def mapping(a):return row(cell(a.revision.course.title,'strong'),cell(a.revision.number),cell(a.revision.get_method_display()),cell(display_date(a.due)),status('overdue' if a.overdue else a.status,'Overdue' if a.overdue else a.get_status_display()),action('View training' if a.status=='completed' else 'Open training',reverse('learn',args=[a.pk])))
    return table_page(request,qs,mapping,'My training','Your personal learning journey and assigned courses.',['Training','Revision','Method','Due date','Status','Actions'],filters=[{'name':'state','label':'Status','value':state,'options':[('','All statuses')]+Assignment.STATES}])

@login_required
@require_GET
def learn(request,pk):
    a=get_object_or_404(Assignment.objects.select_related('employee','revision__course'),pk=pk);check_owner(request.user,a)
    r=a.revision;owner=a.employee.active and a.employee.user_id==request.user.pk;attempts=list(a.attempts.order_by('-number'))
    material=r.materials.all();questions=[]
    if owner and a.status=='progress' and r.needs_quiz and (not r.needs_ack or a.acknowledged_at) and len(attempts)<r.max_attempts:
        questions=[{'id':q.pk,'prompt':q.prompt,'kind':q.kind,'points':q.points,'options':list(enumerate(q.options))} for q in r.questions.all()]
    return render(request,'portal/learn.html',{'title':r.course.title,'subtitle':r.course.code+' · Revision '+r.number,'assignment':a,'revision':r,'materials':material,'attempts':attempts,'questions':questions,'owner':owner,'record':TrainingRecord.objects.filter(assignment=a).first(),'can_manage_assignment':can(request.user,'add_assignment'),'can_verify':can(request.user,'add_trainingrecord') and not owner,'can_grade':can(request.user,'change_attempt') and not owner,'remaining':max(0,r.max_attempts-len(attempts))})

@login_required
@require_POST
def learning_action(request,pk,operation):
    a=get_object_or_404(Assignment.objects.select_related('employee','revision'),pk=pk);check_owner(request.user,a,False)
    if a.revision.method=='chapters' and operation!='start':raise PermissionDenied
    try:
        if operation=='start':start(pk,request.user);messages.success(request,'Training started.')
        elif operation=='ack':acknowledge(pk,request.user,request.POST.get('confirm')=='yes');messages.success(request,'Acknowledgement recorded.')
        elif operation=='finish':finish_self(pk,request.user,request.POST.get('confirm')=='yes');messages.success(request,'Training completed.')
        elif operation=='quiz':
            attempt=submit_quiz(pk,request.user,request.POST);messages.success(request,'Assessment submitted for manual review.' if attempt.status=='review' else f'Assessment {attempt.status}: {attempt.score}%.')
        else:raise Http404
    except ValidationError as ex:messages.error(request,error_text(ex))
    return redirect('learn',pk)

@login_required
@require_GET
def material_file(request,pk):
    m=get_object_or_404(Material.objects.select_related('revision'),pk=pk)
    if not can(request.user,'change_course','view_assignment','change_attempt','add_trainingrecord'):
        if m.revision.method=='chapters':raise PermissionDenied
        authorised=Assignment.objects.filter(revision=m.revision,employee__user=request.user,employee__active=True).exclude(status='cancelled').exists()
        if not authorised and not (see_records(request.user) and Assignment.objects.filter(revision=m.revision,status='completed').exists()): raise PermissionDenied
    return private_response(m.file,m.original_name,inline=request.GET.get('view')=='1')

@require_perm('add_assignment')
@require_POST
def assignment_cancel(request,pk):
    try:cancel_assignment(pk,request.user);messages.success(request,'Assignment cancelled.')
    except ValidationError as ex:messages.error(request,error_text(ex))
    return redirect('learn',pk)

@require_perm('add_assignment')
@require_POST
def assignment_invite(request,pk):
    a=get_object_or_404(Assignment.objects.select_related('employee','revision__course'),pk=pk)
    if a.status not in OPEN: raise PermissionDenied
    tag='resend:'+timezone.localdate().isoformat()
    job=invite(a,tag)
    messages.success(request,'Invitation queued (at most once per day for resends).' if job else 'Employee requires an active account and email.');return redirect('learn',pk)

@require_perm('add_trainingrecord')
@require_http_methods(['GET','POST'])
def verify_training(request,pk):
    a=get_object_or_404(Assignment.objects.select_related('revision','employee'),pk=pk)
    if a.revision.online or a.status not in OPEN or a.employee.user_id==request.user.pk: raise PermissionDenied
    form=EvidenceForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            f=form.cleaned_data['file'];info=inspect_file(f) if f else None
            with transaction.atomic():
                a=Assignment.objects.select_for_update().select_related('revision__course','employee').get(pk=pk)
                if a.status not in OPEN or a.revision.online:raise ValidationError('Training already closed.')
                if a.revision.method=='external' and not f:raise ValidationError('External training requires a certificate or evidence file.')
                if f:Evidence.objects.create(assignment=a,title=form.cleaned_data['title'],file=f,original_name=info['original_name'],sha256=info['sha256'],uploaded_by=request.user)
                complete_locked(a,request.user,note=form.cleaned_data['note'],verified=True)
            messages.success(request,'Verified training recorded.');return redirect('learn',pk)
        except ValidationError as ex:form.add_error(None,error_text(ex))
    return form_page(request,form,'Verify training completion','Record classroom attendance or external qualification evidence.','assignments','Verify & complete')

@login_required
@require_GET
def evidence_file(request,pk):
    ev=get_object_or_404(Evidence.objects.select_related('assignment__employee'),pk=pk);check_owner(request.user,ev.assignment)
    return private_response(ev.file,ev.original_name)

@require_perm('change_attempt')
@require_http_methods(['GET','POST'])
def attempt_review(request,pk):
    attempt=get_object_or_404(Attempt.objects.select_related('assignment__employee','assignment__revision__course'),pk=pk);a=attempt.assignment
    if a.employee.user_id==request.user.pk: raise PermissionDenied
    if request.method=='POST':
        try:grade_attempt(pk,request.user,request.POST);messages.success(request,'Assessment reviewed.');return redirect('learn',a.pk)
        except ValidationError as ex:messages.error(request,error_text(ex))
    questions=[{'id':q.pk,'prompt':q.prompt,'points':q.points,'answer':attempt.answers.get(str(q.pk),'')} for q in a.revision.questions.filter(kind='written')]
    return render(request,'portal/review.html',{'title':'Review assessment','subtitle':a.employee.name+' · '+a.revision.course.title,'attempt':attempt,'questions':questions})

@require_perm('view_trainingrecord')
@require_GET
def records(request):
    qs=record_query(request.GET);department=request.GET.get('department','')
    return table_page(request,qs,lambda r:row(cell(r.employee_name,'strong'),cell(r.course_title),cell(r.revision_number),cell(r.get_method_display()),cell(dt(r.completed_at)),cell(f'{r.score}%' if r.score is not None else '—'),action('Evidence',reverse('learn',args=[r.assignment_id]))),'Training records','Verified training records with revision-specific evidence.',['Employee','Training','Revision','Method','Completed','Score','Actions'],('Export Excel',reverse('exports')),('Imported history',reverse('legacy_records')),[{'name':'department','label':'Department','value':department,'options':[('','All departments')]+[(str(d.pk),d.name) for d in Department.objects.order_by('name')[:200]]}])

@login_required
@require_GET
def legacy_records(request):
    e=employee_for(request.user);qs=LegacyRecord.objects.select_related('employee')
    staff=see_records(request.user)
    if not staff:qs=qs.filter(employee=e) if e else qs.none()
    q=query(request)
    if q:qs=qs.filter(Q(employee__name__icontains=q)|Q(course_title__icontains=q))
    return table_page(request,qs,lambda r:row(cell(r.employee.name,'strong'),cell(r.course_title),cell(display_date(r.completed_on)),cell(r.source_sheet),cell(r.source_cell)),'Imported training history','Historical workbook entries — original dates, no invented revisions or assessment scores.',['Employee','Course (source title)','Completed','Source sheet','Source cell'],('Import workbook',reverse('legacy_import')) if can(request.user,'add_employee') else None)

@require_perm('add_employee')
@require_http_methods(['GET','POST'])
def legacy_import(request):
    form=ImportForm(request.POST or None,request.FILES or None);preview=None
    if request.method=='POST' and form.is_valid():
        try:
            parsed=parse_legacy(form.cleaned_data['workbook'],form.cleaned_data['sheet'])
            preview={k:v for k,v in parsed.items() if k!='rows'}
            if form.cleaned_data['confirm']:
                a,b=apply_legacy(parsed,request.user);messages.success(request,f'Imported {a} employee profiles and {b} training dates. New profiles are inactive until reviewed.');return redirect('legacy_records')
        except (ValidationError,IntegrityError) as ex:form.add_error(None,error_text(ex))
    return render(request,'portal/import.html',{'title':'Import training workbook','subtitle':'Preserve source dates, repeated course columns and historical records.','form':form,'preview':preview})

@require_perm('change_competency')
@require_GET
def competencies(request):
    qs=Competency.objects.select_related('employee','course');q=query(request)
    if q:qs=qs.filter(Q(employee__name__icontains=q)|Q(employee__code__icontains=q)|Q(course__title__icontains=q))
    return table_page(request,qs,lambda c:row(cell(c.employee.name,'strong'),cell(c.course.title),cell(c.required_level),cell(c.achieved_level),status('completed' if c.achieved_level>=c.required_level else 'progress','Meets requirement' if c.achieved_level>=c.required_level else 'Gap'),cell(dt(c.verified_at)),action('Review',reverse('competency_edit',args=[c.pk]))),'Competency matrix','Set training requirements and verify demonstrated competence.',['Employee','Course','Required level','Achieved level','Gap','Verified','Actions'],('Set competency',reverse('competency_new')))

@require_perm('change_competency')
@require_http_methods(['GET','POST'])
def competency_edit(request,pk=None):
    obj=get_object_or_404(Competency,pk=pk) if pk else Competency();form=CompetencyForm(request.POST or None,instance=obj,initial={'employee_code':obj.employee.code} if pk else None)
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                e=Employee.objects.select_for_update().get(pk=form.employee.pk);course=form.cleaned_data['course']
                if e.user_id==request.user.pk:raise ValidationError('An independent QA Manager must verify your competency.')
                if pk and (obj.employee_id!=e.pk or obj.course_id!=course.pk):raise ValidationError('The employee and course cannot be changed for an existing competency.')
                c,_=Competency.objects.get_or_create(employee=e,course=course);c.required_level=form.cleaned_data['required_level'];c.achieved_level=form.cleaned_data['achieved_level'];c.note=form.cleaned_data['note'];c.verified_by=request.user;c.verified_at=timezone.now();c.save();audit(request.user,'competency.verified',c,required=c.required_level,achieved=c.achieved_level)
            messages.success(request,'Competency updated.');return redirect('competencies')
        except ValidationError as ex:form.add_error(None,error_text(ex))
    return form_page(request,form,'Verify competency','Levels 1–5 are independently assessed; online course completion does not certify Level 5.','competencies')

@login_required
@require_GET
def certificates(request):
    staff=can(request.user,'add_certificate');e=employee_for(request.user);qs=Certificate.objects.select_related('employee')
    if not staff:qs=qs.filter(employee=e) if e else qs.none()
    q=query(request)
    if q:qs=qs.filter(Q(title__icontains=q)|Q(employee__name__icontains=q)|Q(registration__icontains=q))
    return table_page(request,qs,lambda c:row(cell(c.employee.name,'strong'),cell(c.title),cell(c.registration or '—'),cell(display_date(c.issued)),cell(display_date(c.expiry)),status('overdue' if c.expired else 'active','Expired' if c.expired else 'Recorded'),action('Download',reverse('certificate_file',args=[c.pk])) if c.file else cell('—')),'Certificates & licences','Track qualifications, licence expiry and private evidence.',['Employee','Certificate','Registration','Issued','Expiry','Status','Evidence'],('Add certificate',reverse('certificate_new')) if staff else None)

@require_perm('add_certificate')
@require_http_methods(['GET','POST'])
def certificate_new(request):
    form=CertificateForm(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            info=inspect_file(form.cleaned_data['file']) if form.cleaned_data.get('file') else None
            with transaction.atomic():
                obj=form.save(commit=False);obj.employee=form.employee
                if info:obj.original_name=info['original_name'];obj.sha256=info['sha256']
                obj.save();audit(request.user,'certificate.created',obj)
            messages.success(request,'Certificate recorded.');return redirect('certificates')
        except ValidationError as ex:form.add_error('file',error_text(ex))
    return form_page(request,form,'Add certificate or licence','Record external qualifications and optional supporting documents.','certificates')

@login_required
@require_GET
def certificate_file(request,pk):
    c=get_object_or_404(Certificate.objects.select_related('employee'),pk=pk)
    if not can(request.user,'add_certificate') and (c.employee.user_id!=request.user.pk or not c.employee.active):raise PermissionDenied
    return private_response(c.file,c.original_name)

@require_perm('view_auditlog')
@require_GET
def audit_log(request):
    qs=AuditLog.objects.select_related('actor');q=query(request)
    if q:qs=qs.filter(Q(action__icontains=q)|Q(target__icontains=q)|Q(actor__username__icontains=q))
    return table_page(request,qs,lambda a:row(cell(timezone.localtime(a.created_at).strftime('%d %b %Y %H:%M')),cell(a.actor.username if a.actor else 'System'),cell(a.action,'strong'),cell(a.target),cell(', '.join(f'{k}: {v}' for k,v in a.details.items()))),'Audit log','Application event history. Super administrators can remove individual entries or clear history; deletions are logged.',['Timestamp','Actor','Action','Target','Details'])

@require_perm('view_outbox')
@require_GET
def notifications(request):
    qs=Outbox.objects.all();q=query(request)
    if q:qs=qs.filter(Q(recipient__icontains=q)|Q(subject__icontains=q)|Q(kind__icontains=q))
    return table_page(request,qs,lambda j:row(cell(j.kind),cell(j.recipient or 'Internal'),cell(j.subject or 'Report generation','strong'),status(j.status),cell(j.attempts),cell(j.last_error or '—'),cell(dt(j.created_at)),action('Review',reverse('outbox_detail',args=[j.pk]))),'Delivery centre','Monitor invitations, reminders, and background jobs.',['Type','Recipient','Subject','Status','Attempts','Last error','Created','Actions'])

@require_perm('view_outbox')
@require_http_methods(['GET','POST'])
def outbox_detail(request,pk):
    job=get_object_or_404(Outbox,pk=pk)
    if request.method=='POST':
        with transaction.atomic():
            job=get_object_or_404(Outbox.objects.select_for_update(),pk=pk)
            if job.status!='failed':raise PermissionDenied
            job.status='queued';job.attempts=0;job.available_at=timezone.now();job.last_error='';job.save(update_fields=['status','attempts','available_at','last_error']);audit(request.user,'outbox.requeued',job)
            if job.kind=='export': ExportJob.objects.filter(pk=job.payload.get('export_id'),status='failed').update(status='queued')
        messages.success(request,'Job queued for retry.');return redirect('notifications')
    return render(request,'portal/job.html',{'title':'Delivery details','subtitle':'Sensitive token content is never displayed.','job':job})

@require_perm('view_trainingrecord')
@require_http_methods(['GET','POST'])
def exports(request):
    if request.method=='POST':
        q=request.POST.get('q','')[:150];department=request.POST.get('department','');department=department if department.isdigit() else ''
        with transaction.atomic():
            from django.contrib.auth import get_user_model
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            if ExportJob.objects.filter(owner=request.user,status='queued').count()>=3:messages.error(request,'You already have three queued exports.');return redirect('exports')
            job=ExportJob.objects.create(owner=request.user,filters={'q':q,'department':department});Outbox.objects.create(kind='export',dedupe_key=f'export:{job.pk}',payload={'export_id':job.pk});audit(request.user,'export.queued',job)
        messages.success(request,'Report queued. Refresh after the background worker runs.');return redirect('exports')
    qs=ExportJob.objects.filter(owner=request.user)
    rows,cursor=paginate(request,qs,lambda j:row(cell(dt(j.created_at)),cell(j.filters.get('q') or 'All records'),status(j.status),action('Download XLSX',reverse('export_file',args=[j.pk])) if j.status=='done' else cell('—')))
    context={'title':'Reports & exports','subtitle':'Generate an Excel report with verified records and imported history.','headers':['Requested','Search filter','Status','Actions']+(['Delete'] if request.user.is_superuser else []),'rows':rows,'next_cursor':cursor,'next_url':next_link(request,cursor),'departments':Department.objects.order_by('name')[:200]}
    return render(request,'portal/rows.html' if request.GET.get('partial')=='1' else 'portal/exports.html',context)

@require_perm('view_trainingrecord')
@require_GET
def export_file(request,pk):
    j=get_object_or_404(ExportJob,pk=pk,owner=request.user,status='done');return private_response(j.file,'training-records.xlsx')

@require_perm('change_sitesetting')
@require_http_methods(['GET','POST'])
def site_settings(request):
    obj,_=SiteSetting.objects.get_or_create(pk=1);form=SettingForm(request.POST or None,instance=obj)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():obj=form.save();audit(request.user,'settings.saved',obj)
        from django.core.cache import cache
        cache.delete('workspace_brand_v2')
        messages.success(request,'Settings updated.');return redirect('site_settings')
    return form_page(request,form,'Workspace settings','Control reminders and refresher schedules. SMTP, database and secrets are managed in the server environment.','dashboard')

@require_perm('view_trainingrecord')
@require_GET
def training_matrix(request):
    course_param=request.GET.get('course','');qs=Course.objects.filter(archived=False).order_by('code')
    if course_param.isdigit():qs=qs.filter(pk=int(course_param))
    courses=list(qs[:6]);ids=[c.pk for c in courses]
    eq=Employee.objects.select_related('department');q=query(request)
    if q:eq=eq.filter(Q(name__icontains=q)|Q(code__icontains=q)|Q(department__name__icontains=q))
    cursor=request.GET.get('cursor','')
    if cursor:
        if not cursor.isdigit() or len(cursor)>19:raise Http404
        eq=eq.filter(pk__lt=int(cursor))
    people=list(eq.order_by('-pk')[:PAGE+1]);more=len(people)>PAGE;people=people[:PAGE];employee_ids=[e.pk for e in people]
    data=TrainingRecord.objects.filter(assignment__employee_id__in=employee_ids,assignment__revision__course_id__in=ids).values('assignment__employee_id','assignment__revision__course_id').annotate(latest=Max('completed_at'))
    dates={(d['assignment__employee_id'],d['assignment__revision__course_id']):d['latest'] for d in data}
    rows=[]
    for e in people:
        cells=[cell(e.name,'strong'),cell(e.department or '—')]
        for c in courses:
            d=dates.get((e.pk,c.pk));cells.append(status('completed',dt(d)) if d else cell('No verified record'))
        rows.append(cells)
    next_cursor=people[-1].pk if more else None
    context={'title':'Training matrix','disable_live_filter':True,'subtitle':'Latest verified completion date per employee and course. Imported history is reported separately. Showing up to six courses at a time.','headers':['Employee','Department']+[c.code+' · '+c.title for c in courses],'rows':rows,'next_cursor':next_cursor,'next_url':next_link(request,next_cursor),'q':q,'secondary':('Training records',reverse('records')),'filters':[{'name':'course','label':'Course','value':course_param,'options':[('','First six current courses')]+[(str(c.pk),c.code+' · '+c.title) for c in Course.objects.filter(archived=False).order_by('code')[:500]]}]}
    return render(request,'portal/rows.html' if request.GET.get('partial')=='1' else 'portal/table.html',context)
