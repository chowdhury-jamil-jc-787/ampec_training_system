"""Explicit, permission-checked deletion plans. Protected identities and live jobs are excluded."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404,redirect,render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from . import models as m
from .services import audit

REGISTRY={
 'employee':(m.Employee,'employees'),'department':(m.Department,'departments'),'course':(m.Course,'library'),
 'revision':(m.Revision,'library'),'material':(m.Material,'library'),'chapter':(m.Chapter,'library'),
 'question':(m.Question,'library'),'assignment':(m.Assignment,'assignments'),'attempt':(m.Attempt,'assignments'),
 'chapter-attempt':(m.ChapterAttempt,'assessment_queue'),'record':(m.TrainingRecord,'records'),
 'evidence':(m.Evidence,'records'),'competency':(m.Competency,'competencies'),'certificate':(m.Certificate,'certificates'),
 'legacy':(m.LegacyRecord,'legacy_records'),'audit':(m.AuditLog,'audit_log'),'delivery':(m.Outbox,'notifications'),
 'export':(m.ExportJob,'exports'),'role':(Group,'roles'),'account':(get_user_model(),'accounts'),
}
ROUTE_KINDS={'employees':'employee','departments':'department','library':'course','assignments':'assignment','records':'record','legacy_records':'legacy','competencies':'competency','certificates':'certificate','audit_log':'audit','notifications':'delivery','exports':'export','roles':'role','accounts':'account','assessment_queue':'chapter-attempt','course_detail':'revision','revision_detail':'chapter','chapter_admin':'question'}


def permitted(user,kind):
    # Deleting controlled training history and audit logs is deliberately super-admin only.
    return user.is_authenticated and user.is_active and user.is_superuser


def add_action(request,obj,cells):
    kind=ROUTE_KINDS.get(request.resolver_match.url_name) if request.resolver_match else None
    if not kind or not permitted(request.user,kind):return cells
    url=reverse('delete_item',args=[kind,obj.pk]);cells.append({'text':'Delete','kind':'danger-action','url':url});return cells


def file_cleanup(qs):
    for obj in qs.iterator(chunk_size=100):
        for field in obj._meta.fields:
            from django.db.models import FileField
            if isinstance(field,FileField):
                f=getattr(obj,field.name)
                if f and f.name:transaction.on_commit(lambda s=f.storage,n=f.name:s.delete(n),robust=True)


def delete_qs(qs):
    file_cleanup(qs);qs.delete()


def remove_assignments(qs):
    ids=list(qs.values_list('pk',flat=True))
    if not ids:return
    # Background delivery rechecks assignment existence; prevent queued/stale data from being delivered.
    for start in range(0,len(ids),500):
        batch=ids[start:start+500]
        if m.Outbox.objects.filter(payload__assignment_id__in=batch,status='running').exists():raise ValidationError('An associated delivery is currently running. Retry after it finishes.')
        m.Outbox.objects.filter(payload__assignment_id__in=batch).delete()
        for model in (m.TrainingRecord,m.Evidence,m.Attempt,m.ChapterAttempt,m.ChapterProgress):delete_qs(model.objects.filter(assignment_id__in=batch))
        delete_qs(m.Assignment.objects.filter(pk__in=batch))


def remove_revision(r):
    remove_assignments(r.assignments.all());delete_qs(r.questions.all());delete_qs(r.chapters.all());delete_qs(r.materials.all());delete_qs(m.Revision.objects.filter(pk=r.pk))


def remove_employee(e,actor):
    if e.user_id and (e.user_id==actor.pk or e.user.is_superuser):raise ValidationError('The current administrator or another super administrator cannot be deleted.')
    if m.Outbox.objects.filter(payload__employee_id=e.pk,status='running').exists():raise ValidationError('Employee delivery is currently running.')
    remove_assignments(e.assignments.all());m.Outbox.objects.filter(payload__employee_id=e.pk).delete()
    for model in (m.Competency,m.LegacyRecord,m.Certificate):delete_qs(model.objects.filter(employee=e))
    user=e.user; e.delete()
    if user:remove_account(user,actor)


def remove_account(user,actor):
    if user.pk==actor.pk or user.is_superuser:raise ValidationError('Protected administrator account.')
    if m.Outbox.objects.filter(payload__account_user_id=user.pk,status='running').exists():raise ValidationError('Account email is currently running.')
    m.Outbox.objects.filter(payload__account_user_id=user.pk).delete()
    m.Employee.objects.filter(user=user).update(user=None,active=False)
    for export in m.ExportJob.objects.filter(owner=user):
        if m.Outbox.objects.filter(payload__export_id=export.pk,status='running').exists():raise ValidationError('A report is currently running.')
        m.Outbox.objects.filter(payload__export_id=export.pk).delete()
    delete_qs(m.ExportJob.objects.filter(owner=user));delete_qs(m.Profile.objects.filter(user=user));user.delete()


def execute(kind,obj,actor):
    if kind=='department':m.Employee.objects.filter(department=obj).update(department=None);obj.delete()
    elif kind=='employee':remove_employee(obj,actor)
    elif kind=='account':remove_account(obj,actor)
    elif kind=='course':
        for r in obj.revisions.all():remove_revision(r)
        m.Competency.objects.filter(course=obj).delete();obj.delete()
    elif kind=='revision':remove_revision(obj)
    elif kind in ('chapter','material','question'):
        if obj.revision.status!='draft':raise ValidationError('This content is part of a published revision. Retire it or delete the entire revision and its associated history.')
        if kind=='material':delete_qs(obj.chapters.all())
        delete_qs(type(obj).objects.filter(pk=obj.pk))
    elif kind in ('assignment','record','attempt','chapter-attempt'):
        aid=obj.pk if kind=='assignment' else obj.assignment_id
        remove_assignments(m.Assignment.objects.filter(pk=aid))
    elif kind=='delivery':
        if obj.status=='running':raise ValidationError('A running job cannot be deleted. Retry after it finishes.')
        if obj.kind=='export':m.ExportJob.objects.filter(pk=obj.payload.get('export_id'),status='queued').update(status='failed')
        obj.delete()
    elif kind=='export':
        if m.Outbox.objects.filter(payload__export_id=obj.pk,status='running').exists():raise ValidationError('A report is currently running.')
        m.Outbox.objects.filter(payload__export_id=obj.pk).delete();delete_qs(m.ExportJob.objects.filter(pk=obj.pk))
    elif kind=='role':
        if obj.name=='Employee':raise ValidationError('The default Employee role is required.')
        obj.delete()
    else:delete_qs(type(obj).objects.filter(pk=obj.pk))


@login_required
@require_http_methods(['GET','POST'])
def delete_item(request,kind,pk):
    if kind not in REGISTRY or not permitted(request.user,kind):raise PermissionDenied
    model,route=REGISTRY[kind];obj=get_object_or_404(model,pk=pk)
    back=reverse(route)
    if kind=='revision':back=reverse('course_detail',args=[obj.course_id])
    if kind in ('material','chapter','question'):back=reverse('revision_detail',args=[obj.revision_id])
    if request.method=='POST':
        if request.POST.get('confirm')!='DELETE':messages.error(request,'Type DELETE to confirm.');return redirect('delete_item',kind,pk)
        try:
            with transaction.atomic():
                obj=get_object_or_404(model.objects.select_for_update(),pk=pk)
                # Lock draft revision before content deletion, matching publication lock discipline.
                if kind in ('chapter','material','question'):
                    revision=m.Revision.objects.select_for_update().get(pk=obj.revision_id)
                    if revision.status!='draft':raise ValidationError('Published content is locked; delete or retire the entire revision instead.')
                target=f'{model.__name__}:{pk}';execute(kind,obj,request.user)
                m.AuditLog.objects.create(actor=request.user,action='admin.deleted',target=target,details={'kind':kind})
            messages.success(request,'Record and its affected dependencies deleted.');return redirect(back)
        except (ValidationError,ProtectedError) as exc:messages.error(request,str(exc));return redirect('delete_item',kind,pk)
    consequence={'employee':'All employee training, certificates, account and history will be deleted.','account':'Login and personal profile are removed; linked employee is deactivated and training history retained.','course':'All revisions, chapters, assessment questions, assignments, completion records and competencies are deleted.','revision':'All chapters, assessment content and associated learner history are deleted.','assignment':'The assignment and all attempt, progress, evidence and completion records are deleted.','record':'The entire associated assignment and assessment history will also be deleted.','attempt':'The entire associated assignment and its evidence will also be deleted.','chapter-attempt':'The entire associated assignment and its evidence will also be deleted.','department':'Employees are retained and become unassigned.','role':'Users lose permissions inherited from this role.','audit':'This event is permanently removed; a new deletion audit event is retained.','delivery':'The queued or finished delivery is removed; a running delivery cannot be interrupted.'}.get(kind,'This item and its dependent draft data will be permanently removed.')
    return render(request,'v2/delete.html',{'title':'Delete '+kind.replace('-',' '),'subtitle':'Permanent administrative action','target':f'{kind} #{pk}','consequence':consequence,'back':back})


@login_required
@require_http_methods(['GET','POST'])
def clear_data(request,kind):
    if kind not in ('audit','delivery') or not permitted(request.user,kind):raise PermissionDenied
    back=reverse('audit_log' if kind=='audit' else 'notifications')
    if request.method=='POST':
        if request.POST.get('confirm')!='DELETE':messages.error(request,'Type DELETE to confirm.');return redirect('clear_data',kind)
        with transaction.atomic():
            if kind=='audit':count=m.AuditLog.objects.count();m.AuditLog.objects.all().delete()
            else:
                jobs=m.Outbox.objects.exclude(status='running');count=jobs.count()
                for job in jobs.filter(kind='export').iterator():m.ExportJob.objects.filter(pk=job.payload.get('export_id'),status='queued').update(status='failed')
                jobs.delete()
            m.AuditLog.objects.create(actor=request.user,action='admin.cleared',target=kind,details={'count':count})
        messages.success(request,f'{count} records cleared. A deletion audit event remains.');return redirect(back)
    return render(request,'v2/delete.html',{'title':'Clear '+kind+' data','subtitle':'Permanent administrative action','target':'All eligible records','consequence':'Running jobs are preserved. A new audit event records the deletion. Queued reports removed from the delivery centre will be marked failed.','back':back})
