from datetime import timedelta
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from .models import Assignment,Certificate,Employee,ExportJob,LoginBucket,Outbox,SiteSetting
from .reporting import generate_export
from .services import OPEN,assign_one,queue_mail

@transaction.atomic
def claim():
    now=timezone.now()
    job=Outbox.objects.select_for_update().filter(Q(status='queued',available_at__lte=now)|Q(status='running',locked_until__lt=now)).order_by('available_at','pk').first()
    if not job:return None
    if job.attempts>=5:
        job.status='failed';job.last_error='Maximum retries reached';job.save(update_fields=['status','last_error']);return None
    job.status='running';job.attempts+=1;job.locked_until=now+timedelta(minutes=30);job.claim_token=secrets.token_hex(24);job.save(update_fields=['status','attempts','locked_until','claim_token'])
    return job

def deliver(job):
    p=job.payload
    if job.kind=='export':
        report=ExportJob.objects.select_related('owner').get(pk=p['export_id'])
        if report.status!='done':generate_export(report)
        return
    eid=p.get('employee_id')
    if eid and not Employee.objects.filter(pk=eid,email__iexact=job.recipient,active=True).exists():return
    aid=p.get('assignment_id')
    if aid and job.subject!='Training completed' and not Assignment.objects.filter(pk=aid,status__in=OPEN,employee__active=True,employee__user__is_active=True).exists():return
    body=job.body
    if p.get('account_user_id'):
        user=get_user_model().objects.filter(pk=p['account_user_id'],is_active=True,email__iexact=job.recipient).first()
        if not user or not user.has_usable_password():return
        if hasattr(user,'employee') and not user.employee.active:return
        token=default_token_generator.make_token(user);uid=urlsafe_base64_encode(force_bytes(user.pk))
        link=settings.SITE_URL+reverse('password_reset_confirm',kwargs={'uidb64':uid,'token':token})
        body=f'Set or reset your Ampec Learning password using this secure link (expires within 24 hours):\n\n{link}\n\nIf you did not request this, contact the QA Manager.'
    if send_mail(job.subject,body,settings.DEFAULT_FROM_EMAIL,[job.recipient],fail_silently=False)!=1:raise RuntimeError('SMTP did not confirm delivery')

def work(limit=30):
    done=0
    for _ in range(limit):
        job=claim()
        if not job:break
        try:deliver(job)
        except Exception as exc:
            status='failed' if job.attempts>=5 else 'queued'
            Outbox.objects.filter(pk=job.pk,claim_token=job.claim_token,status='running').update(status=status,last_error=type(exc).__name__,available_at=timezone.now()+timedelta(minutes=min(60,2**job.attempts)),locked_until=None)
            if status=='failed' and job.kind=='export':ExportJob.objects.filter(pk=job.payload.get('export_id')).exclude(status='done').update(status='failed')
        else:
            Outbox.objects.filter(pk=job.pk,claim_token=job.claim_token,status='running').update(status='sent',finished_at=timezone.now(),locked_until=None,last_error='');done+=1
    return done

def schedule():
    config,_=SiteSetting.objects.get_or_create(pk=1);today=timezone.localdate();horizon=today+timedelta(days=config.reminder_days)
    if config.reminders_enabled:
        qs=Assignment.objects.filter(status__in=OPEN,due__lte=horizon,employee__active=True,employee__user__is_active=True).exclude(employee__email__isnull=True).exclude(employee__email='').select_related('employee','revision__course')
        for a in qs.iterator(chunk_size=500):
            key='overdue' if a.due<today else 'due'
            period=today.strftime('%G-%V') if key=='overdue' else str(a.due)
            queue_mail(f'reminder:{a.pk}:{key}:{period}',a.employee.email,'Training reminder',f'{a.revision.course.title} is due {a.due}.\n{settings.SITE_URL}{reverse("learn",args=[a.pk])}',employee_id=a.employee_id,assignment_id=a.pk)
        for c in Certificate.objects.filter(expiry__gte=today,expiry__lte=horizon,employee__active=True).exclude(employee__email__isnull=True).exclude(employee__email='').select_related('employee').iterator(chunk_size=500):
            queue_mail(f'certificate:{c.pk}:{c.expiry}',c.employee.email,'Certificate expiry reminder',f'{c.title} expires on {c.expiry}. Please contact the QA Manager.',employee_id=c.employee_id)
    if config.auto_refresher:
        for a in Assignment.objects.filter(status='completed',next_due__lte=today,employee__active=True,revision__status='published',revision__course__archived=False).select_related('employee','revision').iterator(chunk_size=300):
            # Only the latest cycle may generate a new one. Lock source; clear its pending scheduling marker after issuing.
            with transaction.atomic():
                current=Assignment.objects.select_for_update().get(pk=a.pk)
                if not current.next_due or current.next_due>today:continue
                # If a newer cycle already exists, no duplicate is created.
                if not Assignment.objects.filter(employee_id=a.employee_id,revision_id=a.revision_id,cycle__gt=a.cycle).exists():
                    assign_one(a.employee_id,a.revision_id,None,today+timedelta(days=14),a.priority,a.required_level,'Scheduled refresher',True,True)
                current.next_due=None;current.save(update_fields=['next_due'])
    LoginBucket.objects.filter(window_end__lt=timezone.now()-timedelta(days=1)).delete()
