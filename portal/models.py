import uuid
from pathlib import Path
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone


def private_path(instance, filename):
    suffix = Path(filename).suffix.lower()[:10]
    return f'files/{uuid.uuid4().hex}{suffix}'


class Department(models.Model):
    name = models.CharField(max_length=120, unique=True)
    active = models.BooleanField(default=True)
    def __str__(self): return self.name


class Employee(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='employee')
    code = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=200)
    email = models.EmailField(max_length=254, blank=True, null=True, unique=True)
    department = models.ForeignKey('portal.Department', null=True, blank=True, on_delete=models.PROTECT)
    designation = models.CharField(max_length=120, blank=True)
    joined = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True, db_index=True)
    legacy_status = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        indexes = [models.Index(fields=['active','id'], name='tms_ix_01'), models.Index(fields=['department','active','id'], name='tms_ix_02')]
    def __str__(self): return self.name


class Course(models.Model):
    code = models.CharField(max_length=80, unique=True)
    title = models.CharField(max_length=220)
    category = models.CharField(max_length=120, default='General')
    description = models.TextField(blank=True)
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        indexes = [models.Index(fields=['archived','id'], name='tms_ix_03')]
    def __str__(self): return f'{self.code} · {self.title}'


class Revision(models.Model):
    METHODS = [('chapters','Chapter-based learning'),('self','Self-training'),('ack','Read & acknowledge'),('quiz','Quiz assessment'),('both','Acknowledgement + quiz'),('classroom','Classroom training'),('external','External training')]
    STATES = [('draft','Draft'),('published','Published'),('retired','Retired')]
    course = models.ForeignKey('portal.Course', on_delete=models.PROTECT, related_name='revisions')
    number = models.CharField(max_length=40)
    release_date = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=16, choices=METHODS, default='chapters')
    pass_mark = models.PositiveSmallIntegerField(default=80, validators=[MinValueValidator(1),MaxValueValidator(100)])
    max_attempts = models.PositiveSmallIntegerField(default=3, validators=[MinValueValidator(1),MaxValueValidator(20)])
    duration = models.PositiveSmallIntegerField(default=15, validators=[MinValueValidator(1),MaxValueValidator(1440)])
    refresher_days = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(3650)])
    acknowledgement = models.TextField(default='I confirm that I have read and understood the assigned training material and will follow its applicable requirements.')
    status = models.CharField(max_length=12, choices=STATES, default='draft')
    exam_paper = models.FileField(upload_to=private_path,max_length=300,blank=True)
    exam_name = models.CharField(max_length=255,blank=True)
    certificate_template = models.FileField(upload_to=private_path,max_length=300,blank=True)
    certificate_name = models.CharField(max_length=255,blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['course','number'],name='unique_course_revision')]
        indexes = [models.Index(fields=['status','id'], name='tms_ix_04'),models.Index(fields=['course','status'], name='tms_ix_05')]
    def __str__(self): return f'{self.course.title} (rev {self.number})'
    @property
    def needs_ack(self): return self.method in ('ack','both')
    @property
    def needs_quiz(self): return self.method in ('quiz','both')
    @property
    def online(self): return self.method in ('chapters','self','ack','quiz','both')


class Material(models.Model):
    revision = models.ForeignKey('portal.Revision', on_delete=models.PROTECT, related_name='materials')
    title = models.CharField(max_length=220)
    file = models.FileField(upload_to=private_path,max_length=300)
    original_name = models.CharField(max_length=255)
    size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self): return self.title
    @property
    def is_pdf(self): return self.original_name.lower().endswith('.pdf')


class Question(models.Model):
    TYPES = [('single','Single choice'),('multi','Multiple choice'),('boolean','True / False'),('written','Written answer')]
    revision = models.ForeignKey('portal.Revision', on_delete=models.PROTECT, related_name='questions')
    chapter = models.ForeignKey('portal.Chapter',null=True,blank=True,on_delete=models.CASCADE,related_name='questions')
    prompt = models.TextField(max_length=4000)
    kind = models.CharField(max_length=10, choices=TYPES, default='single')
    options = models.JSONField(default=list, blank=True)
    correct = models.JSONField(default=list, blank=True)
    points = models.PositiveSmallIntegerField(default=1,validators=[MinValueValidator(1),MaxValueValidator(100)])
    class Meta:
        ordering = ['id']
    def __str__(self): return self.prompt[:80]


class Assignment(models.Model):
    STATES = [('assigned','Not started'),('progress','In progress'),('review','Awaiting review'),('completed','Completed'),('cancelled','Cancelled')]
    employee = models.ForeignKey('portal.Employee', on_delete=models.PROTECT, related_name='assignments')
    revision = models.ForeignKey('portal.Revision', on_delete=models.PROTECT, related_name='assignments')
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='issued_assignments')
    cycle = models.PositiveIntegerField(default=1)
    due = models.DateField(null=True, blank=True)
    priority = models.CharField(max_length=12, choices=[('normal','Normal'),('high','High')],default='normal')
    required_level = models.PositiveSmallIntegerField(default=3,validators=[MinValueValidator(2),MaxValueValidator(5)])
    instructions = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATES, default='assigned')
    assigned_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    next_due = models.DateField(null=True, blank=True)
    issued_certificate = models.FileField(upload_to=private_path,max_length=300,blank=True)
    issued_certificate_name = models.CharField(max_length=255,blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['employee','revision','cycle'],name='unique_assignment_cycle')]
        indexes = [models.Index(fields=['employee','status','id'], name='tms_ix_06'),models.Index(fields=['status','due','id'], name='tms_ix_07'),models.Index(fields=['revision','status','id'], name='tms_ix_08'),models.Index(fields=['status','next_due','id'], name='tms_ix_09')]
    def __str__(self): return f'{self.employee} / {self.revision}'
    @property
    def overdue(self): return bool(self.due and self.due < timezone.localdate() and self.status in ('assigned','progress','review'))


class Attempt(models.Model):
    assignment = models.ForeignKey('portal.Assignment', on_delete=models.PROTECT, related_name='attempts')
    number = models.PositiveSmallIntegerField()
    answers = models.JSONField(default=dict)
    marks = models.JSONField(default=dict)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=[('review','Awaiting review'),('passed','Passed'),('failed','Failed')])
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['assignment','number'],name='unique_attempt_number')]
        indexes = [models.Index(fields=['status','id'], name='tms_ix_10')]
    def __str__(self): return f'Attempt {self.number}: {self.assignment}'


class TrainingRecord(models.Model):
    assignment = models.OneToOneField('portal.Assignment', on_delete=models.PROTECT, related_name='record')
    employee_name = models.CharField(max_length=200)
    employee_code = models.CharField(max_length=64)
    course_title = models.CharField(max_length=220)
    document_code = models.CharField(max_length=80)
    revision_number = models.CharField(max_length=40)
    method = models.CharField(max_length=16,choices=Revision.METHODS)
    completed_at = models.DateTimeField()
    acknowledgement = models.TextField(blank=True)
    acknowledged_at = models.DateTimeField(null=True,blank=True)
    score = models.PositiveSmallIntegerField(null=True,blank=True)
    attempt_number = models.PositiveSmallIntegerField(null=True,blank=True)
    evidence_note = models.TextField(blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL)
    class Meta:
        indexes = [models.Index(fields=['completed_at','id'], name='tms_ix_11'),models.Index(fields=['document_code','id'], name='tms_ix_12')]
    def __str__(self): return f'{self.employee_name}: {self.course_title}'


class Evidence(models.Model):
    assignment = models.ForeignKey('portal.Assignment', on_delete=models.PROTECT, related_name='evidence')
    title = models.CharField(max_length=220)
    file = models.FileField(upload_to=private_path,max_length=300)
    original_name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)


class Competency(models.Model):
    employee = models.ForeignKey('portal.Employee',on_delete=models.PROTECT)
    course = models.ForeignKey('portal.Course',on_delete=models.PROTECT)
    required_level = models.PositiveSmallIntegerField(default=1,validators=[MinValueValidator(1),MaxValueValidator(5)])
    achieved_level = models.PositiveSmallIntegerField(default=1,validators=[MinValueValidator(1),MaxValueValidator(5)])
    note = models.TextField(blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.SET_NULL)
    verified_at = models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['employee','course'],name='unique_employee_competency')]


class Certificate(models.Model):
    employee = models.ForeignKey('portal.Employee',on_delete=models.PROTECT,related_name='certificates')
    title = models.CharField(max_length=220)
    registration = models.CharField(max_length=120,blank=True)
    issued = models.DateField(null=True,blank=True)
    expiry = models.DateField(null=True,blank=True,db_index=True)
    file = models.FileField(upload_to=private_path,blank=True,max_length=300)
    original_name = models.CharField(max_length=255,blank=True)
    sha256 = models.CharField(max_length=64,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    @property
    def expired(self): return bool(self.expiry and self.expiry < timezone.localdate())


class LegacyRecord(models.Model):
    employee = models.ForeignKey('portal.Employee',on_delete=models.PROTECT,related_name='legacy_records')
    course_title = models.CharField(max_length=220)
    completed_on = models.DateField()
    source_sheet = models.CharField(max_length=100)
    source_cell = models.CharField(max_length=32)
    source_digest = models.CharField(max_length=64)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['source_digest','source_sheet','source_cell'],name='unique_legacy_source_cell')]
        indexes = [models.Index(fields=['employee','completed_on'], name='tms_ix_13')]


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.SET_NULL)
    action = models.CharField(max_length=64,db_index=True)
    target = models.CharField(max_length=160)
    details = models.JSONField(default=dict,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        indexes = [models.Index(fields=['created_at','id'], name='tms_ix_14')]


class Outbox(models.Model):
    kind = models.CharField(max_length=32,default='mail')
    dedupe_key = models.CharField(max_length=190,unique=True)
    recipient = models.EmailField(blank=True)
    subject = models.CharField(max_length=200,blank=True)
    body = models.TextField(blank=True)
    payload = models.JSONField(default=dict,blank=True)
    status = models.CharField(max_length=12,choices=[('queued','Queued'),('running','Processing'),('sent','Done'),('failed','Failed')],default='queued')
    attempts = models.PositiveSmallIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    locked_until = models.DateTimeField(null=True,blank=True)
    claim_token = models.CharField(max_length=64,blank=True)
    last_error = models.CharField(max_length=240,blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True,blank=True)
    class Meta:
        indexes = [models.Index(fields=['status','available_at','id'], name='tms_ix_15')]


class ExportJob(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    filters = models.JSONField(default=dict)
    file = models.FileField(upload_to=private_path,blank=True,max_length=300)
    status = models.CharField(max_length=12,choices=[('queued','Queued'),('done','Ready'),('failed','Failed')],default='queued')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True,blank=True)


class LoginBucket(models.Model):
    key = models.CharField(max_length=64,unique=True)
    count = models.PositiveIntegerField(default=0)
    window_end = models.DateTimeField(db_index=True)


class SiteSetting(models.Model):
    company = models.CharField(max_length=120,default='Ampec Technologies')
    portal_name = models.CharField(max_length=80,default='Ampec Learning')
    reminder_days = models.PositiveSmallIntegerField(default=3,validators=[MaxValueValidator(90)])
    reminders_enabled = models.BooleanField(default=True)
    auto_refresher = models.BooleanField(default=False)


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='learning_profile')
    name = models.CharField(max_length=200, blank=True)
    avatar = models.ImageField(upload_to=private_path, max_length=300, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    birthday = models.DateField(null=True, blank=True)
    blood_group = models.CharField(max_length=3, blank=True, choices=[(x,x) for x in ('A+','A-','B+','B-','AB+','AB-','O+','O-')])
    updated_at = models.DateTimeField(auto_now=True)


class Chapter(models.Model):
    revision = models.ForeignKey(Revision, on_delete=models.CASCADE, related_name='chapters')
    material = models.ForeignKey(Material, on_delete=models.PROTECT, related_name='chapters')
    position = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=180)
    first_page = models.PositiveIntegerField()
    last_page = models.PositiveIntegerField()
    file = models.FileField(upload_to=private_path, max_length=300)
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['position','pk']
        constraints = [models.UniqueConstraint(fields=['revision','position'],name='unique_revision_chapter')]
    def __str__(self): return self.title


class ChapterAttempt(models.Model):
    assignment = models.ForeignKey(Assignment,on_delete=models.CASCADE,related_name='chapter_attempts')
    chapter = models.ForeignKey(Chapter,on_delete=models.PROTECT,related_name='attempts')
    number = models.PositiveSmallIntegerField()
    answers = models.JSONField(default=dict)
    marks = models.JSONField(default=dict)
    score = models.PositiveSmallIntegerField(null=True,blank=True)
    objective_score = models.PositiveSmallIntegerField(null=True,blank=True)
    status = models.CharField(max_length=10,choices=Attempt._meta.get_field('status').choices)
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL,null=True,blank=True,on_delete=models.SET_NULL,related_name='chapter_reviews')
    reviewed_at = models.DateTimeField(null=True,blank=True)
    feedback = models.TextField(blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['assignment','chapter','number'],name='unique_chapter_attempt')]
        indexes = [models.Index(fields=['assignment','chapter','status'],name='ch_attempt_lookup'),models.Index(fields=['status','id'],name='ch_review_queue')]


class ChapterProgress(models.Model):
    assignment = models.ForeignKey(Assignment,on_delete=models.CASCADE,related_name='chapter_progress')
    chapter = models.ForeignKey(Chapter,on_delete=models.PROTECT,related_name='progress')
    read_at = models.DateTimeField(null=True,blank=True)
    passed_at = models.DateTimeField(null=True,blank=True)
    score = models.PositiveSmallIntegerField(null=True,blank=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['assignment','chapter'],name='unique_chapter_progress')]
