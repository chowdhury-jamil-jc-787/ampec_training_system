"""Course authoring, learner chapter view, assessment grading and certificates."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction,IntegrityError
from django.db.models import Count,Max,Q
from django.http import FileResponse,Http404
from django.shortcuts import get_object_or_404,redirect,render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET,require_POST,require_http_methods
from .models import Revision,Material,Question,Chapter,ChapterAttempt,ChapterProgress,Assignment,TrainingRecord
from .permissions import can,check_owner,require_perm
from .forms import QuestionForm
from .files import inspect_file,private_response
from .services import audit,OPEN,start
from .chapter_pdf import split_pdf,make_chapters,pdf_reader,certificate_pdf
from .chapter_services import next_chapter,mark_read,submit_chapter,review_chapter
from . import views as old


class UploadPDF(forms.Form):
    title=forms.CharField(max_length=220,label='Material title')
    file=forms.FileField(label='Training PDF',widget=forms.ClearableFileInput(attrs={'accept':'application/pdf'}))
    pages_per_chapter=forms.IntegerField(min_value=1,max_value=30,initial=3,help_text='Automatically divide this PDF into smaller page ranges. Every range becomes a chapter.')


class PublishFiles(forms.Form):
    exam_paper=forms.FileField(required=False,label='Approved exam paper (PDF)',widget=forms.ClearableFileInput(attrs={'accept':'application/pdf'}),help_text='Private reference for QA. Learners only see the assessment questions configured for each chapter.')
    certificate_template=forms.FileField(required=False,label='Certificate template (PDF)',widget=forms.ClearableFileInput(attrs={'accept':'application/pdf'}),help_text='An individual verification page will be appended to the uploaded certificate design when training is completed.')


@require_perm('change_course')
@require_GET
def revision_detail(request,pk):
    r=get_object_or_404(Revision.objects.select_related('course'),pk=pk)
    qs=r.chapters.annotate(question_count=Count('questions')).select_related('material')
    def mapping(ch):
        return old.row(old.cell(f'{ch.position:02d}'),old.cell(ch.title,'strong'),old.cell(f'{ch.first_page}–{ch.last_page}'),old.cell(ch.material.title),old.cell(ch.question_count),old.status('completed' if ch.question_count else 'progress','Ready' if ch.question_count else 'Needs exam'),old.action('Open chapter',reverse('chapter_admin',args=[ch.pk])))
    rows,cursor=old.paginate(request,qs,mapping)
    missing=r.chapters.annotate(n=Count('questions')).filter(n=0).count()
    context={'title':r.course.title,'subtitle':f'{r.course.code} · Revision {r.number}','revision':r,'rows':rows,'headers':['No.','Chapter','PDF pages','Material','Questions','Readiness','Actions']+(['Delete'] if request.user.is_superuser else []),'next_cursor':cursor,'next_url':old.next_link(request,cursor),'chapter_count':r.chapters.count(),'missing_count':missing,'materials':r.materials.order_by('-pk')[:100]}
    return render(request,'portal/rows.html' if request.GET.get('partial')=='1' else 'v2/revision.html',context)


@require_perm('change_course')
@require_http_methods(['GET','POST'])
def material_add(request,pk):
    r=get_object_or_404(Revision.objects.select_related('course'),pk=pk)
    if r.status!='draft':raise PermissionDenied
    form=UploadPDF(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        f=form.cleaned_data['file']
        try:
            info=inspect_file(f,{'.pdf'});parts=split_pdf(f,form.cleaned_data['pages_per_chapter'])
            with transaction.atomic():
                r=Revision.objects.select_for_update().get(pk=pk)
                if r.status!='draft' or r.chapters.count()+len(parts)>100:raise ValidationError('Revision is locked or chapter limit reached.')
                r.method='chapters';r.save(update_fields=['method'])
                m=Material.objects.create(revision=r,title=form.cleaned_data['title'],file=f,**info)
                make_chapters(r,m,parts);audit(request.user,'pdf.split',m,chapters=len(parts))
            messages.success(request,f'PDF uploaded and divided into {len(parts)} chapters. Add assessment questions to each.');return redirect('revision_detail',pk)
        except ValidationError as ex:form.add_error('file',old.error_text(ex))
    return old.form_page(request,form,'Upload PDF & create chapters',r.course.title,'library','Upload and split PDF')


@require_perm('change_course')
@require_http_methods(['GET','POST'])
def publication_files(request,pk):
    r=get_object_or_404(Revision,pk=pk)
    if r.status!='draft':raise PermissionDenied
    form=PublishFiles(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            files=[(name,form.cleaned_data[name]) for name in ('exam_paper','certificate_template') if form.cleaned_data[name]]
            if not files:raise ValidationError('Choose at least one PDF to upload.')
            for name,f in files:pdf_reader(f);f.seek(0)
            with transaction.atomic():
                r=Revision.objects.select_for_update().get(pk=pk)
                if r.status!='draft':raise ValidationError('Revision already locked.')
                for name,f in files:
                    field=getattr(r,name);old_path=field.name;store=field.storage
                    setattr(r,name,f);setattr(r,'exam_name' if name=='exam_paper' else 'certificate_name',inspect_file(f,{'.pdf'})['original_name'])
                    if old_path:transaction.on_commit(lambda path=old_path,storage=store:storage.delete(path))
                r.save();audit(request.user,'publication.files_updated',r)
            messages.success(request,'Publication files saved.');return redirect('revision_detail',pk)
        except ValidationError as ex:form.add_error(None,old.error_text(ex))
    return old.form_page(request,form,'Upload exam paper & certificate','Both files are required before publication.','library','Save publication files')


@require_perm('change_course')
@require_GET
def publication_file(request,pk,kind):
    r=get_object_or_404(Revision,pk=pk)
    if kind=='exam':return private_response(r.exam_paper,r.exam_name)
    if kind=='certificate':return private_response(r.certificate_template,r.certificate_name)
    raise Http404


@require_perm('change_course')
@require_POST
def publish(request,pk):
    try:
        with transaction.atomic():
            r=get_object_or_404(Revision.objects.select_for_update().select_related('course'),pk=pk)
            if r.status!='draft' or r.course.archived:raise ValidationError('Only a current draft can be published.')
            if not r.exam_paper or not r.certificate_template:raise ValidationError('Upload both the approved exam paper and certificate template.')
            if not r.chapters.exists():raise ValidationError('Upload a PDF and create chapters first.')
            if r.chapters.annotate(n=Count('questions')).filter(n=0).exists():raise ValidationError('Every chapter requires at least one exam question.')
            for ch in r.chapters.all():
                if ch.material.revision_id!=r.pk or not ch.file:raise ValidationError('Invalid chapter source.')
            r.method='chapters';r.status='published';r.published_at=timezone.now();r.save(update_fields=['method','status','published_at']);audit(request.user,'revision.published',r)
        messages.success(request,'Published successfully. Your course is ready to assign.')
    except ValidationError as ex:messages.error(request,old.error_text(ex))
    return redirect('revision_detail',pk)


@require_perm('change_course')
@require_GET
def chapter_admin(request,pk):
    ch=get_object_or_404(Chapter.objects.select_related('revision__course','material'),pk=pk)
    def mapping(q):return old.row(old.cell(q.prompt,'strong'),old.cell(q.get_kind_display()),old.cell(q.points),old.cell(', '.join(str(i+1) for i in q.correct) or 'Manual'),old.action('Edit',reverse('question_edit',args=[q.pk])) if ch.revision.status=='draft' else old.cell('Locked'))
    rows,cursor=old.paginate(request,ch.questions.all(),mapping)
    ctx={'title':ch.title,'subtitle':ch.revision.course.title,'chapter':ch,'rows':rows,'headers':['Question','Type','Points','Correct options','Actions']+(['Delete'] if request.user.is_superuser else []),'next_cursor':cursor,'next_url':old.next_link(request,cursor)}
    return render(request,'portal/rows.html' if request.GET.get('partial')=='1' else 'v2/chapter_admin.html',ctx)


@require_perm('change_course')
@require_http_methods(['GET','POST'])
def chapter_edit(request,pk):
    ch=get_object_or_404(Chapter.objects.select_related('revision'),pk=pk)
    if ch.revision.status!='draft':raise PermissionDenied
    class Form(forms.ModelForm):
        class Meta:model=Chapter;fields=['title']
    form=Form(request.POST or None,instance=ch)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            r=Revision.objects.select_for_update().get(pk=ch.revision_id)
            if r.status!='draft':raise PermissionDenied
            form.save();audit(request.user,'chapter.renamed',ch)
        return redirect('chapter_admin',pk)
    return old.form_page(request,form,'Rename chapter',ch.title,'library')


@require_perm('change_course')
@require_http_methods(['GET','POST'])
def question_edit(request,chapter_pk=None,revision_pk=None,pk=None):
    if pk:q=get_object_or_404(Question.objects.select_related('chapter','revision'),pk=pk);ch=q.chapter
    elif chapter_pk:ch=get_object_or_404(Chapter.objects.select_related('revision'),pk=chapter_pk);q=Question(revision=ch.revision,chapter=ch)
    else:return redirect('revision_detail',revision_pk)
    if not ch or ch.revision.status!='draft':raise PermissionDenied
    form=QuestionForm(request.POST or None,instance=q)
    if request.method=='POST' and form.is_valid():
        try:
            with transaction.atomic():
                r=Revision.objects.select_for_update().get(pk=ch.revision_id)
                if r.status!='draft' or (not pk and ch.questions.count()>=100):raise ValidationError('Revision is locked or question limit reached.')
                obj=form.save();audit(request.user,'chapter.question_saved',obj)
            messages.success(request,'Assessment question saved.');return redirect('chapter_admin',ch.pk)
        except (ValidationError,IntegrityError) as ex:form.add_error(None,old.error_text(ex))
    return render(request,'v2/question.html',{'form':form,'title':'Edit question' if pk else 'Create assessment question','subtitle':ch.title,'chapter':ch,'question':q if pk else None})


@login_required
@require_GET
def chapter_file(request,pk,assignment_pk=None):
    ch=get_object_or_404(Chapter.objects.select_related('revision'),pk=pk)
    if not can(request.user,'change_course','view_assignment','change_attempt','add_trainingrecord'):
        if not assignment_pk:raise PermissionDenied
        a=get_object_or_404(Assignment.objects.select_related('employee','revision'),pk=assignment_pk,revision=ch.revision)
        check_owner(request.user,a,False)
        if a.status=='cancelled' or a.status=='assigned':raise PermissionDenied
        current=next_chapter(a)
        if a.status!='completed' and (not current or ch.position>current.position):raise PermissionDenied
    return private_response(ch.file,f'Chapter-{ch.position}.pdf',inline=request.GET.get('view')=='1')


@login_required
@require_GET
def learn(request,pk):
    a=get_object_or_404(Assignment.objects.select_related('employee','revision__course'),pk=pk);check_owner(request.user,a)
    if a.revision.method!='chapters':return old.learn(request,pk)
    owner=a.employee.active and a.employee.user_id==request.user.pk;r=a.revision
    progress={p.chapter_id:p for p in a.chapter_progress.all()};chapters=list(r.chapters.all());current=next((ch for ch in chapters if not (progress.get(ch.pk) and progress[ch.pk].passed_at)),None)
    selected=current or (chapters[-1] if chapters else None)
    if request.GET.get('chapter','').isdigit():
        candidate=next((ch for ch in chapters if ch.pk==int(request.GET['chapter'])),None)
        if candidate and (not owner or a.status=='completed' or (current and candidate.position<=current.position)):selected=candidate
    cards=[]
    for ch in chapters:
        p=progress.get(ch.pk);done=bool(p and p.passed_at)
        locked=owner and a.status!='completed' and bool(current and ch.position>current.position)
        cards.append({'chapter':ch,'done':done,'locked':locked,'active':selected and selected.pk==ch.pk,'score':p.score if p else None})
    attempts=list(a.chapter_attempts.filter(chapter=selected).order_by('-number')) if selected else []
    p=progress.get(selected.pk) if selected else None
    questions=[];ready=owner and a.status=='progress' and selected and current and selected.pk==current.pk and p and p.read_at and len(attempts)<r.max_attempts
    if ready:questions=[{'id':q.pk,'prompt':q.prompt,'kind':q.kind,'points':q.points,'options':list(enumerate(q.options))} for q in selected.questions.all()]
    done=sum(c['done'] for c in cards)
    return render(request,'v2/learn.html',{'title':r.course.title,'subtitle':f'{r.course.code} · Revision {r.number}','assignment':a,'revision':r,'owner':owner,'selected':selected,'current':current,'cards':cards,'progress':p,'attempts':attempts,'last_attempt':attempts[0] if attempts else None,'questions':questions,'remaining':max(0,r.max_attempts-len(attempts)),'attempt_no':len(attempts)+1,'done_count':done,'chapter_count':len(chapters),'percent':round(done*100/max(1,len(chapters))),'can_grade':can(request.user,'change_attempt') and not owner,'can_issue_certificate':can(request.user,'add_certificate') and not owner,'can_manage_assignment':can(request.user,'add_assignment'),'record':TrainingRecord.objects.filter(assignment=a).first()})


@login_required
@require_POST
def chapter_action(request,pk,cid,operation):
    a=get_object_or_404(Assignment.objects.select_related('employee'),pk=pk);check_owner(request.user,a,False)
    get_object_or_404(Chapter,pk=cid,revision_id=a.revision_id)
    try:
        if operation=='read':mark_read(pk,cid,request.user,request.POST.get('confirm')=='yes');messages.success(request,'Chapter read. Your assessment is unlocked.')
        elif operation=='submit':
            att=submit_chapter(pk,cid,request.user,request.POST);messages.success(request,'Written answers submitted for review.' if att.status=='review' else f'Assessment {att.status}: {att.score}%.')
        else:raise Http404
    except ValidationError as ex:messages.error(request,old.error_text(ex))
    return redirect(reverse('learn',args=[pk])+f'?chapter={cid}')


@require_perm('change_attempt')
@require_GET
def assessment_queue(request):
    qs=ChapterAttempt.objects.select_related('assignment__employee','chapter__revision__course');state=request.GET.get('state','review');q=old.query(request)
    if state in ('review','passed','failed'):qs=qs.filter(status=state)
    if q:qs=qs.filter(Q(assignment__employee__name__icontains=q)|Q(chapter__revision__course__title__icontains=q)|Q(chapter__title__icontains=q))
    return old.table_page(request,qs,lambda x:old.row(old.cell(x.assignment.employee.name,'strong'),old.cell(x.chapter.revision.course.title),old.cell(x.chapter.title),old.cell(x.number),old.cell(old.dt(x.submitted_at)),old.status(x.status),old.action('Review',reverse('chapter_review',args=[x.pk]))),'Assessment centre','Review written responses; objective answers are graded automatically.',['Employee','Course','Chapter','Attempt','Submitted','Status','Actions'],filters=[{'name':'state','label':'Review status','value':state,'options':[('review','Awaiting review'),('passed','Passed'),('failed','Failed'),('all','All results')]}])


@require_perm('change_attempt')
@require_http_methods(['GET','POST'])
def chapter_review(request,pk):
    att=get_object_or_404(ChapterAttempt.objects.select_related('assignment__employee','chapter__revision__course'),pk=pk)
    if att.assignment.employee.user_id==request.user.pk:raise PermissionDenied
    if request.method=='POST':
        try:review_chapter(pk,request.user,request.POST);messages.success(request,'Assessment reviewed and learner progression updated.');return redirect('assessment_queue')
        except ValidationError as ex:messages.error(request,old.error_text(ex))
    questions=[]
    for q in att.chapter.questions.all():
        answer=att.answers.get(str(q.pk),'');answer_text=answer if q.kind=='written' else ', '.join(q.options[i] for i in answer if isinstance(i,int) and 0<=i<len(q.options))
        questions.append({'id':q.pk,'prompt':q.prompt,'kind':q.kind,'points':q.points,'answer':answer_text,'mark':att.marks.get(str(q.pk))})
    return render(request,'v2/review.html',{'title':'Review assessment','subtitle':f'{att.assignment.employee.name} · {att.chapter.title}','attempt':att,'questions':questions})


@login_required
@require_GET
def course_certificate(request,pk):
    a=get_object_or_404(Assignment.objects.select_related('revision__course','employee'),pk=pk,status='completed');check_owner(request.user,a)
    if not TrainingRecord.objects.filter(assignment=a).exists():raise Http404
    if a.issued_certificate:return private_response(a.issued_certificate,a.issued_certificate_name)
    if not a.revision.certificate_template:raise Http404
    return FileResponse(certificate_pdf(a),as_attachment=True,filename=f'AMPEC-certificate-{a.pk}.pdf',content_type='application/pdf')


@require_perm('add_certificate')
@require_http_methods(['GET','POST'])
def issue_certificate(request,pk):
    a=get_object_or_404(Assignment.objects.select_related('employee','revision__course'),pk=pk,status='completed')
    if a.employee.user_id==request.user.pk:raise PermissionDenied
    class Form(forms.Form):
        file=forms.FileField(label='Signed employee certificate (PDF)',widget=forms.ClearableFileInput(attrs={'accept':'application/pdf'}))
    form=Form(request.POST or None,request.FILES or None)
    if request.method=='POST' and form.is_valid():
        try:
            f=form.cleaned_data['file'];pdf_reader(f);f.seek(0);meta=inspect_file(f,{'.pdf'})
            with transaction.atomic():
                a=Assignment.objects.select_for_update().get(pk=pk,status='completed')
                if not TrainingRecord.objects.filter(assignment=a).exists():raise ValidationError('Training record is missing.')
                old_path=a.issued_certificate.name;store=a.issued_certificate.storage
                a.issued_certificate=f;a.issued_certificate_name=meta['original_name'];a.save(update_fields=['issued_certificate','issued_certificate_name']);audit(request.user,'certificate.issued',a,sha256=meta['sha256'])
                if old_path:transaction.on_commit(lambda:store.delete(old_path),robust=True)
            messages.success(request,'Signed certificate issued. The employee can download it now.');return redirect('learn',pk)
        except ValidationError as ex:form.add_error('file',old.error_text(ex))
    return old.form_page(request,form,'Issue signed certificate',f'{a.employee.name} · {a.revision.course.title}','assignments','Upload certificate')
