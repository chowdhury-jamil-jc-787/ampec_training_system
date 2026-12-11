"""Chapter progression. Every state transition is checked inside a DB transaction."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from .models import Assignment, Chapter, ChapterAttempt, ChapterProgress
from .services import _lock, _assert_learner, audit, calculate_score, complete_locked
from .permissions import can


def next_chapter(a):
    return a.revision.chapters.exclude(pk__in=a.chapter_progress.filter(passed_at__isnull=False).values('chapter_id')).order_by('position').first()


def check_chapter(a, ch):
    if a.revision_id != ch.revision_id or a.revision.method != 'chapters':
        raise ValidationError('Chapter does not belong to this assignment.')


@transaction.atomic
def mark_read(aid, cid, user, confirm):
    a=_lock(aid);_assert_learner(a,user)
    ch=Chapter.objects.get(pk=cid);check_chapter(a,ch)
    current=next_chapter(a)
    if not confirm or a.status!='progress' or not current or current.pk!=ch.pk:
        raise ValidationError('Start the assignment and complete earlier chapters before continuing.')
    progress,_=ChapterProgress.objects.get_or_create(assignment=a,chapter=ch)
    if not progress.read_at:
        progress.read_at=timezone.now();progress.save(update_fields=['read_at']);audit(user,'chapter.read',ch,assignment=a.pk)


def finish_chapter(a, ch, attempt, actor):
    if attempt.status!='passed':
        a.status='progress';a.save(update_fields=['status']);return
    p=ChapterProgress.objects.get(assignment=a,chapter=ch)
    p.passed_at=timezone.now();p.score=attempt.score;p.save(update_fields=['passed_at','score'])
    a.status='progress';a.save(update_fields=['status'])
    if not next_chapter(a):
        scores=list(a.chapter_progress.filter(passed_at__isnull=False).values_list('score',flat=True))
        a.acknowledged_at=timezone.now();a.save(update_fields=['acknowledged_at'])
        complete_locked(a,actor,score=sum(scores)//len(scores),note='All chapters passed. Final score is the mean of chapter scores.',verified=bool(attempt.reviewed_by_id))


@transaction.atomic
def submit_chapter(aid,cid,user,post):
    a=_lock(aid);_assert_learner(a,user);ch=Chapter.objects.get(pk=cid);check_chapter(a,ch)
    current=next_chapter(a)
    if a.status!='progress' or not current or current.pk!=ch.pk or not a.chapter_progress.filter(chapter=ch,read_at__isnull=False).exists():
        raise ValidationError('Read this chapter and confirm understanding before starting the assessment.')
    number=(a.chapter_attempts.filter(chapter=ch).aggregate(n=Max('number'))['n'] or 0)+1
    if number>a.revision.max_attempts:raise ValidationError('Attempt limit reached. Contact the QA Manager.')
    if post.get('attempt_no')!=str(number):raise ValidationError('This assessment has already been submitted. Reload the chapter.')
    questions=list(ch.questions.order_by('id'))
    if not questions:raise ValidationError('No questions configured for this chapter.')
    answers={};marks={};pending=False;objective=[]
    for q in questions:
        k=str(q.pk);key=f'q_{k}'
        if q.kind=='written':
            value=post.get(key,'').strip()
            if not value or len(value)>4000:raise ValidationError('Provide written answers of 1–4000 characters.')
            answers[k]=value;pending=True;continue
        try:values=sorted(set(int(v) for v in post.getlist(key)))
        except (ValueError,TypeError):raise ValidationError('Invalid selection.')
        if not values or any(v<0 or v>=len(q.options) for v in values) or (q.kind in ('single','boolean') and len(values)!=1):raise ValidationError('Answer all objective questions.')
        answers[k]=values;marks[k]=q.points if values==sorted(q.correct) else 0;objective.append(q)
    objective_score=calculate_score(objective,marks) if objective else None
    score=None if pending else calculate_score(questions,marks)
    status='review' if pending else 'passed' if score>=a.revision.pass_mark else 'failed'
    att=ChapterAttempt.objects.create(assignment=a,chapter=ch,number=number,answers=answers,marks=marks,score=score,objective_score=objective_score,status=status)
    audit(user,'chapter.assessment_submitted',att,status=status,objective_score=objective_score)
    if pending:a.status='review';a.save(update_fields=['status'])
    else:finish_chapter(a,ch,att,user)
    return att


@transaction.atomic
def review_chapter(pk,user,post):
    if not can(user,'change_attempt'):raise ValidationError('Not authorised to review.')
    item=ChapterAttempt.objects.get(pk=pk);a=_lock(item.assignment_id)
    att=ChapterAttempt.objects.select_for_update().select_related('chapter').get(pk=pk)
    ch=att.chapter;check_chapter(a,ch)
    if a.employee.user_id==user.pk or a.status!='review' or att.status!='review' or not a.employee.active:
        raise ValidationError('This review is unavailable or requires an independent reviewer.')
    questions=list(ch.questions.all());marks=dict(att.marks)
    for q in questions:
        if q.kind!='written':continue
        try:value=int(post.get(f'mark_{q.pk}',''))
        except (ValueError,TypeError):raise ValidationError('Enter whole-number marks for every written answer.')
        if not 0<=value<=q.points:raise ValidationError(f'Marks must be between 0 and {q.points}.')
        marks[str(q.pk)]=value
    att.marks=marks;att.score=calculate_score(questions,marks);att.status='passed' if att.score>=a.revision.pass_mark else 'failed'
    att.reviewed_by=user;att.reviewed_at=timezone.now();att.feedback=post.get('feedback','').strip()[:4000];att.save(update_fields=['marks','score','status','reviewed_by','reviewed_at','feedback'])
    audit(user,'chapter.assessment_reviewed',att,score=att.score);finish_chapter(a,ch,att,user);return att
