"""Integration tests for the rebuilt course, profile, identity and deletion flows."""

from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.test import TestCase, override_settings
from django.urls import reverse

from pypdf import PdfWriter, PdfReader

from .models import (
    Employee,
    Course,
    Revision,
    Material,
    Chapter,
    Question,
    Assignment,
    ChapterAttempt,
    ChapterProgress,
    TrainingRecord,
    Outbox,
    AuditLog,
    Profile,
)

from .services import (
    assign_one,
    start,
    provision_employee,
)

from .chapter_services import (
    mark_read,
    submit_chapter,
    review_chapter,
)


def sample_pdf(pages=1, name='training.pdf'):
    writer = PdfWriter()

    for _ in range(pages):
        writer.add_blank_page(
            width=595,
            height=842,
        )

    buffer = BytesIO()
    writer.write(buffer)

    return SimpleUploadedFile(
        name,
        buffer.getvalue(),
        content_type='application/pdf',
    )


class V2Tests(TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)

        cls.override = override_settings(
            STORAGES={
                'default': {
                    'BACKEND': (
                        'django.core.files.storage.FileSystemStorage'
                    ),
                    'OPTIONS': {
                        'location': cls.tmp.name,
                        'base_url': None,
                    },
                },
                'staticfiles': {
                    'BACKEND': (
                        'django.contrib.staticfiles.storage.StaticFilesStorage'
                    ),
                },
            },
            PASSWORD_HASHERS=[
                'django.contrib.auth.hashers.MD5PasswordHasher'
            ],
        )

        cls.override.enable()
        cls.addClassCleanup(cls.override.disable)

        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        U = get_user_model()

        cls.admin = U.objects.create_superuser(
            'admin',
            'admin@example.test',
            'Admin-Password-2026!',
        )

        cls.student = U.objects.create_user(
            'student@example.test',
            'student@example.test',
            'Test-Password-2026!',
        )

        cls.other = U.objects.create_user(
            'other@example.test',
            'other@example.test',
            'Test-Password-2026!',
        )

        cls.employee = Employee.objects.create(
            code='E01',
            name='Example Student',
            user=cls.student,
            email=cls.student.email,
        )

        cls.course = Course.objects.create(
            code='C01',
            title='Example course',
        )

        cls.rev = Revision.objects.create(
            course=cls.course,
            number='1',
            method='chapters',
            pass_mark=70,
            max_attempts=3,
        )

        call_command(
            'setup_roles',
            verbosity=0,
        )

    def upload_course(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            reverse(
                'material_add',
                args=[self.rev.pk],
            ),
            {
                'title': 'Training PDF',
                'pages_per_chapter': 2,
                'file': sample_pdf(3),
            },
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        self.assertEqual(
            self.rev.chapters.count(),
            2,
        )

        self.ch1, self.ch2 = list(
            self.rev.chapters.all()
        )

        self.q1 = Question.objects.create(
            revision=self.rev,
            chapter=self.ch1,
            prompt='Select A',
            kind='single',
            options=['A', 'B'],
            correct=[0],
            points=10,
        )

        self.q2 = Question.objects.create(
            revision=self.rev,
            chapter=self.ch2,
            prompt='Explain A',
            kind='written',
            points=10,
        )

        self.client.post(
            reverse(
                'publication_files',
                args=[self.rev.pk],
            ),
            {
                'exam_paper': sample_pdf(
                    name='exam.pdf'
                ),
                'certificate_template': sample_pdf(
                    name='certificate.pdf'
                ),
            },
        )

        self.client.post(
            reverse(
                'publish',
                args=[self.rev.pk],
            )
        )

        self.rev.refresh_from_db()

        self.assertEqual(
            self.rev.status,
            'published',
        )

    def assignment(self):
        self.upload_course()

        assignment = assign_one(
            self.employee.pk,
            self.rev.pk,
            self.admin,
            send_email=False,
        )

        start(
            assignment.pk,
            self.student,
        )

        return assignment

    def test_pdf_splitting(self):
        self.upload_course()

        self.assertEqual(
            (
                self.ch1.first_page,
                self.ch1.last_page,
            ),
            (1, 2),
        )

        self.assertEqual(
            (
                self.ch2.first_page,
                self.ch2.last_page,
            ),
            (3, 3),
        )

        with self.ch1.file.open('rb') as file:
            self.assertEqual(
                len(PdfReader(file).pages),
                2,
            )

    def test_publishing_requires_exam_template_and_questions(self):
        self.client.force_login(self.admin)

        self.client.post(
            reverse(
                'publish',
                args=[self.rev.pk],
            )
        )

        self.rev.refresh_from_db()

        self.assertEqual(
            self.rev.status,
            'draft',
        )

        self.client.post(
            reverse(
                'material_add',
                args=[self.rev.pk],
            ),
            {
                'title': 'PDF',
                'pages_per_chapter': 1,
                'file': sample_pdf(),
            },
        )

        self.client.post(
            reverse(
                'publication_files',
                args=[self.rev.pk],
            ),
            {
                'exam_paper': sample_pdf(),
                'certificate_template': sample_pdf(),
            },
        )

        self.client.post(
            reverse(
                'publish',
                args=[self.rev.pk],
            )
        )

        self.rev.refresh_from_db()

        self.assertEqual(
            self.rev.status,
            'draft',
        )

    def test_sequential_assessment_and_certificate(self):
        assignment = self.assignment()

        self.client.force_login(self.student)

        # Chapter 2 must remain locked until Chapter 1
        # has been successfully completed.

        self.assertEqual(
            self.client.get(
                reverse(
                    'chapter_file',
                    args=[
                        assignment.pk,
                        self.ch2.pk,
                    ],
                )
            ).status_code,
            403,
        )

        with self.assertRaises(ValidationError):
            mark_read(
                assignment.pk,
                self.ch2.pk,
                self.student,
                True,
            )

        with self.assertRaises(ValidationError):
            submit_chapter(
                assignment.pk,
                self.ch1.pk,
                self.student,
                {},
            )

        # Complete Chapter 1.

        mark_read(
            assignment.pk,
            self.ch1.pk,
            self.student,
            True,
        )

        post = QueryDict(
            '',
            mutable=True,
        )

        post['attempt_no'] = '1'
        post[f'q_{self.q1.pk}'] = '0'

        attempt = submit_chapter(
            assignment.pk,
            self.ch1.pk,
            self.student,
            post,
        )

        self.assertEqual(
            attempt.score,
            100,
        )

        self.assertFalse(
            TrainingRecord.objects.filter(
                assignment=assignment,
            ).exists()
        )

        # Chapter 2 should now be unlocked.

        chapter_response = self.client.get(
            reverse(
                'chapter_file',
                args=[
                    assignment.pk,
                    self.ch2.pk,
                ],
            )
        )

        self.assertEqual(
            chapter_response.status_code,
            200,
        )

        self.assertTrue(
            chapter_response.streaming
        )

        # IMPORTANT:
        # Consume the streaming response completely.
        # Django's test client performs safe cleanup.
        # Do not call chapter_response.close() manually.

        chapter_content = b''.join(
            chapter_response.streaming_content
        )

        self.assertTrue(
            chapter_content.startswith(b'%PDF')
        )

        with BytesIO(chapter_content) as chapter_buffer:
            chapter_pdf = PdfReader(chapter_buffer)

            self.assertEqual(
                len(chapter_pdf.pages),
                1,
            )

        # Verify that MySQL remains usable after streaming.

        self.assertTrue(
            Assignment.objects.filter(
                pk=assignment.pk
            ).exists()
        )

        # Complete Chapter 2 reading.

        mark_read(
            assignment.pk,
            self.ch2.pk,
            self.student,
            True,
        )

        post = QueryDict(
            '',
            mutable=True,
        )

        post['attempt_no'] = '1'
        post[f'q_{self.q2.pk}'] = 'An explanation'

        attempt = submit_chapter(
            assignment.pk,
            self.ch2.pk,
            self.student,
            post,
        )

        self.assertEqual(
            attempt.status,
            'review',
        )

        self.assertFalse(
            TrainingRecord.objects.filter(
                assignment=assignment,
            ).exists()
        )

        # Certificate must not be available before
        # written assessment approval.

        self.assertEqual(
            self.client.get(
                reverse(
                    'course_certificate',
                    args=[assignment.pk],
                )
            ).status_code,
            404,
        )

        # Administrator marks the written assessment.

        review_chapter(
            attempt.pk,
            self.admin,
            {
                f'mark_{self.q2.pk}': '8',
                'feedback': 'Good explanation',
            },
        )

        assignment.refresh_from_db()

        self.assertEqual(
            assignment.status,
            'completed',
        )

        self.assertEqual(
            assignment.record.score,
            90,
        )

        # Download the completed training certificate.

        response = self.client.get(
            reverse(
                'course_certificate',
                args=[assignment.pk],
            )
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertTrue(
            response.streaming
        )

        # IMPORTANT:
        # Reading the complete streaming response allows
        # Django to close it safely without breaking
        # the active MySQL test transaction.

        certificate_content = b''.join(
            response.streaming_content
        )

        self.assertTrue(
            certificate_content.startswith(b'%PDF')
        )

        with BytesIO(certificate_content) as certificate_buffer:
            certificate_pdf = PdfReader(
                certificate_buffer
            )

            self.assertEqual(
                len(certificate_pdf.pages),
                2,
            )

        # Do not call response.close() here.

        # Confirm database connectivity and verify that
        # exactly one completion record was created.

        self.assertTrue(
            Assignment.objects.filter(
                pk=assignment.pk,
                status='completed',
            ).exists()
        )

        self.assertEqual(
            TrainingRecord.objects.filter(
                assignment=assignment,
            ).count(),
            1,
        )

    def test_review_and_access_denials(self):
        assignment = self.assignment()

        self.client.force_login(self.other)

        self.assertEqual(
            self.client.get(
                reverse(
                    'learn',
                    args=[assignment.pk],
                )
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.get(
                reverse(
                    'publication_file',
                    args=[
                        self.rev.pk,
                        'exam',
                    ],
                )
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.get(
                reverse('roles')
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.get(
                reverse(
                    'delete_item',
                    args=[
                        'assignment',
                        assignment.pk,
                    ],
                )
            ).status_code,
            403,
        )

    def test_direct_password_and_invite_modes(self):
        direct = Employee.objects.create(
            code='D1',
            name='Direct user',
            email='direct@example.test',
        )

        user = provision_employee(
            direct,
            self.admin,
            'direct',
            'Strong!UnrelatedPassword963',
        )

        self.assertTrue(
            user.check_password(
                'Strong!UnrelatedPassword963'
            )
        )

        self.assertFalse(
            Outbox.objects.filter(
                payload__account_user_id=user.pk,
            ).exists()
        )

        invite = Employee.objects.create(
            code='D2',
            name='Invite user',
            email='invite@example.test',
        )

        user = provision_employee(
            invite,
            self.admin,
            'invite',
        )

        self.assertTrue(
            Outbox.objects.filter(
                payload__account_user_id=user.pk,
            ).exists()
        )

    def test_profile_update(self):
        self.client.force_login(self.student)

        response = self.client.post(
            reverse('profile'),
            {
                'name': 'New Name',
                'phone': '0400000000',
                'birthday': '1995-06-01',
                'blood_group': 'O+',
            },
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        self.employee.refresh_from_db()

        self.assertEqual(
            self.employee.name,
            'New Name',
        )

        self.assertEqual(
            Profile.objects.get(
                user=self.student
            ).blood_group,
            'O+',
        )

    def test_confirmed_deletion(self):
        assignment = self.assignment()

        self.client.force_login(self.admin)

        self.assertEqual(
            self.client.get(
                reverse(
                    'delete_item',
                    args=[
                        'assignment',
                        assignment.pk,
                    ],
                )
            ).status_code,
            200,
        )

        self.assertTrue(
            Assignment.objects.filter(
                pk=assignment.pk
            ).exists()
        )

        self.client.post(
            reverse(
                'delete_item',
                args=[
                    'assignment',
                    assignment.pk,
                ],
            ),
            {
                'confirm': 'DELETE',
            },
        )

        self.assertFalse(
            Assignment.objects.filter(
                pk=assignment.pk
            ).exists()
        )

        self.assertTrue(
            AuditLog.objects.filter(
                action='admin.deleted',
            ).exists()
        )

    def test_custom_admin_rendering(self):
        self.client.force_login(self.admin)

        routes = [
            ('roles', []),
            ('role_new', []),
            ('accounts', []),
            ('profile', []),
            ('assessment_queue', []),
            ('revision_detail', [self.rev.pk]),
        ]

        for route, args in routes:
            self.assertEqual(
                self.client.get(
                    reverse(
                        route,
                        args=args,
                    )
                ).status_code,
                200,
                route,
            )