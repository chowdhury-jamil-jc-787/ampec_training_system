from datetime import timedelta
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from .models import Assignment,Attempt,AuditLog,Competency,Employee,Outbox,Revision,TrainingRecord
from .permissions import ROLE_LEARNER, can

OPEN=('assigned','progress','review')

def audit(actor,action,obj,**details):
    return AuditLog.objects.create(actor=actor if getattr(actor,'is_authenticated',False) else None,action=action,target=f'{type(obj).__name__}:{obj.pk}',details=details)

def queue_mail(key,recipient,subject,body,**payload):
    if not recipient: return None
    return Outbox.objects.get_or_create(dedupe_key=key,defaults={'recipient':recipient,'subject':subject,'body':body,'payload':payload})[0]

def invite(a,tag='initial'):
    if not a.employee.active or not a.employee.email or not a.employee.user_id: return None
    link=settings.SITE_URL+reverse('learn',args=[a.pk])
    return queue_mail(f'assignment:{a.pk}:{tag}',a.employee.email,'Ampec training assignment',f'Hello {a.employee.name},\n\nYou have been assigned {a.revision.course.title}, revision {a.revision.number}.\nDue: {a.due or "No deadline"}\n\nSign in to complete your training: {link}\n\nAmpec Learning',employee_id=a.employee_id,assignment_id=a.pk)

@transaction.atomic
def provision_employee(e,actor,mode="invite",password=None):
    if not can(actor,'add_employee'): raise ValidationError('You are not authorised to provision accounts.')
    e=Employee.objects.select_for_update().get(pk=e.pk)
    if not e.active or not e.email: raise ValidationError('An active employee with an email is required.')
    User=get_user_model()
    if e.user_id: user=e.user
    else:
        if User.objects.filter(username__iexact=e.email).exists() or User.objects.filter(email__iexact=e.email).exists(): raise ValidationError('An account already uses this email. Ask the administrator to link the verified identity.')
        user=User.objects.create_user(username=e.email.lower(),email=e.email,password=secrets.token_urlsafe(48))
        group,_=Group.objects.get_or_create(name=ROLE_LEARNER); user.groups.add(group)
        e.user=user; e.save(update_fields=['user'])
    if user.is_superuser or not user.is_active or ((user.is_staff or user.groups.exclude(name=ROLE_LEARNER).exists() or user.user_permissions.exists()) and not actor.is_superuser): raise ValidationError('Account setup is not available for this account.')
    if mode=='direct':
        from django.contrib.auth.password_validation import validate_password
        validate_password(password or '',user)
        user.set_password(password);user.save(update_fields=['password'])
        Outbox.objects.filter(payload__account_user_id=user.pk,status__in=('queued','failed')).delete()
        audit(actor,'account.password_set',e)
        return user
    if mode!='invite':raise ValidationError('Invalid account setup mode.')
    # Token generated only at send time; no plaintext credentials or token in database.
    queue_mail(f'account:{user.pk}:{secrets.token_hex(8)}',e.email,'Set up your Ampec Learning account','',account_user_id=user.pk,employee_id=e.pk)
    audit(actor,'account.setup_queued',e)
    return user

@transaction.atomic
def assign_one(employee_id,revision_id,actor,due=None,priority='normal',required_level=3,instructions='',repeat=False,send_email=True):
    if actor is not None and not can(actor,'add_assignment'): raise ValidationError('You are not authorised to assign training.')
    r=Revision.objects.select_for_update().select_related('course').get(pk=revision_id)
    if r.status!='published' or r.course.archived: raise ValidationError('Only published, current courses can be assigned.')
    e=Employee.objects.select_for_update().get(pk=employee_id)
    if not e.active: return None
    qs=Assignment.objects.filter(employee=e,revision=r)
    if qs.filter(status__in=OPEN).exists() or (qs.exists() and not repeat): return None
    cycle=(qs.aggregate(n=Max('cycle'))['n'] or 0)+1
    a=Assignment.objects.create(employee=e,revision=r,assigned_by=actor if getattr(actor,"is_authenticated",False) else None,cycle=cycle,due=due,priority=priority,required_level=required_level,instructions=instructions)
    c,_=Competency.objects.get_or_create(employee=e,course=r.course,defaults={'required_level':required_level})
    if c.required_level<required_level: c.required_level=required_level;c.save(update_fields=['required_level'])
    audit(actor,'assignment.created',a,revision=r.number,cycle=cycle)
    if send_email: invite(a)
    return a


def _lock(aid): return Assignment.objects.select_for_update().select_related('revision__course','employee').get(pk=aid)

def _assert_learner(a,user):
    if not a.employee.active or a.employee.user_id!=user.pk or not user.is_active: raise ValidationError('This training is not assigned to your active account.')
    if a.status in ('cancelled','completed'): raise ValidationError('This assignment is closed.')


def complete_locked(a,actor,score=None,attempt=None,note='',verified=False):
    if a.status=='completed': return a.record
    if a.status=='cancelled': raise ValidationError('Cancelled assignments cannot be completed.')
    r=a.revision; now=timezone.now()
    if r.method=='chapters' and (not r.chapters.exists() or r.chapters.exclude(pk__in=a.chapter_progress.filter(passed_at__isnull=False).values('chapter_id')).exists()):
        raise ValidationError('All required chapters must be passed before completion.')
    a.status='completed'; a.completed_at=now
    if r.refresher_days: a.next_due=timezone.localdate()+timedelta(days=r.refresher_days)
    a.save(update_fields=['status','completed_at','next_due'])
    record=TrainingRecord.objects.create(assignment=a,employee_name=a.employee.name,employee_code=a.employee.code,course_title=r.course.title,document_code=r.course.code,revision_number=r.number,method=r.method,completed_at=now,acknowledgement=r.acknowledgement if a.acknowledged_at else '',acknowledged_at=a.acknowledged_at,score=score,attempt_number=attempt.number if attempt else None,evidence_note=note,verified_by=actor if verified else None)
    audit(actor,'training.completed',a,score=score,revision=r.number)
    if a.employee.email: queue_mail(f'completion:{a.pk}',a.employee.email,'Training completed',f'Your training {r.course.title} (revision {r.number}) has been recorded as completed.',employee_id=a.employee_id,assignment_id=a.pk)
    return record

@transaction.atomic
def start(aid,user):
    a=_lock(aid); _assert_learner(a,user)
    if not a.revision.online: raise ValidationError('A trainer will record this training.')
    if a.status=='assigned':
        a.status='progress';a.started_at=timezone.now();a.save(update_fields=['status','started_at']);audit(user,'training.started',a)
    return a

@transaction.atomic
def acknowledge(aid,user,confirmed):
    a=_lock(aid); _assert_learner(a,user)
    if not confirmed or not a.revision.needs_ack or a.status!='progress': raise ValidationError('Start the training and confirm the acknowledgement.')
    if not a.acknowledged_at:
        a.acknowledged_at=timezone.now();a.save(update_fields=['acknowledged_at']);audit(user,'training.acknowledged',a,revision=a.revision.number)
    if not a.revision.needs_quiz: complete_locked(a,user)
    return a

@transaction.atomic
def finish_self(aid,user,confirmed):
    a=_lock(aid); _assert_learner(a,user)
    if a.revision.method!='self' or a.status!='progress' or not confirmed: raise ValidationError('Start and confirm completion of the self-training.')
    return complete_locked(a,user)


def calculate_score(questions,marks):
    total=sum(q.points for q in questions)
    if not total: raise ValidationError('Assessment has no valid questions.')
    return sum(int(marks.get(str(q.pk),0)) for q in questions)*100//total

@transaction.atomic
def submit_quiz(aid,user,post):
    a=_lock(aid); _assert_learner(a,user); r=a.revision
    if a.status!='progress' or not r.needs_quiz or (r.needs_ack and not a.acknowledged_at): raise ValidationError('Complete the previous training steps first.')
    number=a.attempts.count()+1
    if post.get('attempt_no') != str(number): raise ValidationError('This assessment was already submitted or is out of date. Reload the assignment.')
    if number>r.max_attempts: raise ValidationError('Maximum attempts reached. Contact the QA Manager.')
    questions=list(r.questions.all())
    if not questions: raise ValidationError('This assessment has no questions.')
    answers={};marks={};pending=False
    for q in questions:
        key=f'q_{q.pk}'
        if q.kind=='written':
            value=post.get(key,'').strip()
            if not value or len(value)>4000: raise ValidationError('Provide a written answer of up to 4000 characters for every written question.')
            answers[str(q.pk)]=value;pending=True;continue
        try: values=sorted(set(int(v) for v in post.getlist(key)))
        except (ValueError,TypeError): raise ValidationError('Invalid answer.')
        if not values or any(v<0 or v>=len(q.options) for v in values) or (q.kind in ('single','boolean') and len(values)!=1): raise ValidationError('Answer every question using the available options.')
        answers[str(q.pk)]=values; marks[str(q.pk)]=q.points if values==sorted(q.correct) else 0
    score=None if pending else calculate_score(questions,marks)
    status='review' if pending else 'passed' if score>=r.pass_mark else 'failed'
    attempt=Attempt.objects.create(assignment=a,number=number,answers=answers,marks=marks,score=score,status=status)
    audit(user,'quiz.submitted',attempt,number=number,status=status,score=score)
    if pending: a.status='review';a.save(update_fields=['status'])
    elif status=='passed': complete_locked(a,user,score,attempt)
    return attempt

@transaction.atomic
def grade_attempt(attempt_id,user,post):
    if not can(user,'change_attempt'): raise ValidationError('You are not authorised to review assessments.')
    attempt=Attempt.objects.select_related('assignment').get(pk=attempt_id)
    a=_lock(attempt.assignment_id)
    if a.employee.user_id==user.pk: raise ValidationError('An independent trainer must review your assessment.')
    attempt=Attempt.objects.select_for_update().get(pk=attempt_id)
    if a.status!='review' or attempt.status!='review': raise ValidationError('This attempt has already been reviewed or closed.')
    questions=list(a.revision.questions.all()); marks=dict(attempt.marks)
    for q in questions:
        if q.kind!='written': continue
        try: value=int(post.get(f'mark_{q.pk}',''))
        except ValueError: raise ValidationError('Provide whole-number marks for all written answers.')
        if not 0<=value<=q.points: raise ValidationError('Mark must be within the available points.')
        marks[str(q.pk)]=value
    score=calculate_score(questions,marks);attempt.marks=marks;attempt.score=score;attempt.status='passed' if score>=a.revision.pass_mark else 'failed';attempt.reviewed_by=user;attempt.reviewed_at=timezone.now();attempt.save(update_fields=['marks','score','status','reviewed_by','reviewed_at'])
    audit(user,'quiz.reviewed',attempt,score=score)
    if attempt.status=='passed': complete_locked(a,user,score,attempt,verified=True)
    else: a.status='progress';a.save(update_fields=['status'])
    return attempt

@transaction.atomic
def cancel_assignment(aid,user):
    if not can(user,'add_assignment'): raise ValidationError('You are not authorised to cancel training.')
    a=_lock(aid)
    if a.status not in OPEN: raise ValidationError('Only open assignments can be cancelled.')
    a.status='cancelled';a.save(update_fields=['status']);audit(user,'assignment.cancelled',a)
    return a
