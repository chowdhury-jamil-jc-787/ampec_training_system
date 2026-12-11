from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from django.http import QueryDict
from django.core.exceptions import ValidationError
from openpyxl import Workbook

from .models import (
    Department,
    Employee,
    Course,
    Revision,
    Material,
    Question,
    Assignment,
    Attempt,
    TrainingRecord,
    Outbox,
    AuditLog,
    LegacyRecord,
    ExportJob,
)

from .services import (
    assign_one,
    start,
    acknowledge,
    submit_quiz,
    grade_attempt,
)

from .files import inspect_file
from .imports import parse_legacy, apply_legacy
from .reporting import safe_cell
from .auth_views import take_budget


@override_settings(
    PASSWORD_HASHERS=[
        'django.contrib.auth.hashers.MD5PasswordHasher'
    ],
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    SECURE_SSL_REDIRECT=False,
)
class TrainingSecurityTests(TestCase):

    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()

        cls.storage_override = override_settings(
            STORAGES={
                'default': {
                    'BACKEND': 'django.core.files.storage.FileSystemStorage',
                    'OPTIONS': {
                        'location': cls.temp.name,
                    },
                },
                'staticfiles': {
                    'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
                },
            }
        )

        cls.storage_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.storage_override.disable()
        cls.temp.cleanup()

    @classmethod
    def setUpTestData(cls):
        call_command('setup_roles', verbosity=0)

        U = get_user_model()

        cls.qa = U.objects.create_user(
            'qa@example.test',
            email='qa@example.test',
            password='Very-strong-QA-123',
        )
        cls.qa.groups.add(Group.objects.get(name='QA Manager'))

        cls.trainer = U.objects.create_user(
            'trainer@example.test',
            password='Very-strong-trainer-123',
        )
        cls.trainer.groups.add(Group.objects.get(name='Trainer'))

        cls.one = U.objects.create_user(
            'one@example.test',
            email='one@example.test',
            password='Very-strong-user-123',
        )

        cls.two = U.objects.create_user(
            'two@example.test',
            email='two@example.test',
            password='Very-strong-user-456',
        )

        dep = Department.objects.create(name='Production')

        cls.e1 = Employee.objects.create(
            user=cls.one,
            code='E001',
            name='Employee One',
            email=cls.one.email,
            department=dep,
        )

        cls.e2 = Employee.objects.create(
            user=cls.two,
            code='E002',
            name='Employee Two',
            email=cls.two.email,
            department=dep,
        )

        cls.course = Course.objects.create(
            code='T-01',
            title='Quality training',
        )

        cls.rev = Revision.objects.create(
            course=cls.course,
            number='1.0',
            status='published',
            method='both',
            pass_mark=80,
            max_attempts=2,
            published_at=timezone.now(),
        )

        cls.q = Question.objects.create(
            revision=cls.rev,
            prompt='Choose the controlled answer.',
            kind='single',
            options=['Incorrect', 'Correct'],
            correct=[1],
            points=1,
        )

        data = SimpleUploadedFile(
            'controlled.pdf',
            b'%PDF-1.4\n%%EOF',
            content_type='application/pdf',
        )

        meta = inspect_file(data)

        cls.m = Material.objects.create(
            revision=cls.rev,
            title='Controlled material',
            file=data,
            **meta,
        )

        cls.a = assign_one(
            cls.e1.pk,
            cls.rev.pk,
            cls.qa,
            send_email=False,
        )

    def answers(self, value='1', number='1'):
        q = QueryDict('', mutable=True)
        q['attempt_no'] = number
        q.setlist(f'q_{self.q.pk}', [value])
        return q

    def ready(self):
        start(self.a.pk, self.one)
        acknowledge(self.a.pk, self.one, True)

    def test_anonymous_is_redirected(self):
        self.assertEqual(
            self.client.get(reverse('dashboard')).status_code,
            302,
        )

    def test_learner_dashboard_and_training_render(self):
        self.client.force_login(self.one)

        self.assertEqual(
            self.client.get(reverse('dashboard')).status_code,
            200,
        )

        self.assertContains(
            self.client.get(reverse('my_training')),
            'Quality training',
        )

    def test_qa_pages_render(self):
        self.client.force_login(self.qa)

        pages = [
            'dashboard',
            'employees',
            'departments',
            'library',
            'assignments',
            'records',
            'training_matrix',
            'competencies',
            'certificates',
            'notifications',
            'audit_log',
            'exports',
            'legacy_import',
        ]

        for name in pages:
            with self.subTest(name=name):
                self.assertEqual(
                    self.client.get(reverse(name)).status_code,
                    200,
                )

    def test_student_cannot_manage(self):
        self.client.force_login(self.one)

        pages = [
            'employees',
            'library',
            'assignments',
            'records',
            'audit_log',
            'exports',
        ]

        for name in pages:
            self.assertEqual(
                self.client.get(reverse(name)).status_code,
                403,
            )

    def test_trainer_cannot_manage_employees_or_publish(self):
        self.client.force_login(self.trainer)

        self.assertEqual(
            self.client.get(reverse('assignments')).status_code,
            200,
        )

        self.assertEqual(
            self.client.get(reverse('employees')).status_code,
            403,
        )

        self.assertEqual(
            self.client.post(
                reverse('publish', args=[self.rev.pk])
            ).status_code,
            403,
        )

    def test_private_file_and_assignment_ownership(self):
        self.client.force_login(self.two)

        self.assertEqual(
            self.client.get(
                reverse('learn', args=[self.a.pk])
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.get(
                reverse('material_file', args=[self.m.pk])
            ).status_code,
            403,
        )

        self.client.force_login(self.one)

        response = self.client.get(
            reverse('material_file', args=[self.m.pk]) + '?view=1'
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(
            response['X-Frame-Options'],
            'SAMEORIGIN',
        )

        self.assertTrue(response.streaming)

        # IMPORTANT:
        # Consume the streaming response instead of calling
        # response.close() directly.
        #
        # Django's test client handles stream cleanup safely,
        # without prematurely closing the MySQL connection.

        content = b''.join(response.streaming_content)

        self.assertEqual(
            content,
            b'%PDF-1.4\n%%EOF',
        )

        # Verify that the active database transaction
        # remains usable after streaming the file.

        self.assertTrue(
            Assignment.objects.filter(
                pk=self.a.pk
            ).exists()
        )

    def test_no_direct_media_route(self):
        self.client.force_login(self.one)

        self.assertEqual(
            self.client.get(
                '/private-not-served/' + self.m.file.name
            ).status_code,
            404,
        )

    def test_learner_cannot_post_to_another_assignment(self):
        self.client.force_login(self.two)

        self.assertEqual(
            self.client.post(
                reverse(
                    'learning_action',
                    args=[self.a.pk, 'start'],
                )
            ).status_code,
            403,
        )

    def test_csrf_is_required(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.one)

        self.assertEqual(
            c.post(
                reverse(
                    'learning_action',
                    args=[self.a.pk, 'start'],
                )
            ).status_code,
            403,
        )

    def test_ack_is_required_for_combined_quiz(self):
        start(self.a.pk, self.one)

        with self.assertRaises(ValidationError):
            submit_quiz(
                self.a.pk,
                self.one,
                self.answers(),
            )

        self.assertFalse(
            TrainingRecord.objects.filter(
                assignment=self.a
            ).exists()
        )

    def test_ack_only_does_not_complete_combined_training(self):
        self.ready()
        self.a.refresh_from_db()

        self.assertIsNotNone(self.a.acknowledged_at)
        self.assertEqual(self.a.status, 'progress')

    def test_quiz_pass_creates_one_record_and_no_duplicate(self):
        self.ready()

        attempt = submit_quiz(
            self.a.pk,
            self.one,
            self.answers(),
        )

        self.assertEqual(attempt.score, 100)

        record = TrainingRecord.objects.get(
            assignment=self.a
        )

        self.assertEqual(record.revision_number, '1.0')
        self.assertEqual(record.score, 100)
        self.assertTrue(record.acknowledgement)

        with self.assertRaises(ValidationError):
            submit_quiz(
                self.a.pk,
                self.one,
                self.answers(),
            )

        self.assertEqual(
            TrainingRecord.objects.filter(
                assignment=self.a
            ).count(),
            1,
        )

    def test_failed_quiz_is_not_completion_and_retry_is_deduplicated(self):
        self.ready()

        a = submit_quiz(
            self.a.pk,
            self.one,
            self.answers('0'),
        )

        self.assertEqual(a.status, 'failed')

        self.assertFalse(
            TrainingRecord.objects.filter(
                assignment=self.a
            ).exists()
        )

        with self.assertRaises(ValidationError):
            submit_quiz(
                self.a.pk,
                self.one,
                self.answers('0'),
            )

        self.assertEqual(
            Attempt.objects.filter(
                assignment=self.a
            ).count(),
            1,
        )

        a = submit_quiz(
            self.a.pk,
            self.one,
            self.answers('1', '2'),
        )

        self.assertEqual(a.status, 'passed')

    def test_max_attempts(self):
        self.ready()

        submit_quiz(
            self.a.pk,
            self.one,
            self.answers('0'),
        )

        submit_quiz(
            self.a.pk,
            self.one,
            self.answers('0', '2'),
        )

        with self.assertRaises(ValidationError):
            submit_quiz(
                self.a.pk,
                self.one,
                self.answers('1', '3'),
            )

        self.assertFalse(
            TrainingRecord.objects.filter(
                assignment=self.a
            ).exists()
        )

    def test_correct_answers_not_rendered_as_answer_key(self):
        self.ready()
        self.client.force_login(self.one)

        response = self.client.get(
            reverse('learn', args=[self.a.pk])
        )

        self.assertContains(
            response,
            'Choose the controlled answer.',
        )

        self.assertNotContains(response, 'correct-mark')
        self.assertNotContains(response, '✓ Correct')

    def test_published_content_cannot_be_edited(self):
        self.client.force_login(self.qa)

        self.assertEqual(
            self.client.get(
                reverse(
                    'revision_edit',
                    args=[self.rev.pk],
                )
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.post(
                reverse(
                    'material_remove',
                    args=[self.m.pk],
                )
            ).status_code,
            403,
        )

        self.assertEqual(
            self.client.post(
                reverse(
                    'question_remove',
                    args=[self.q.pk],
                )
            ).status_code,
            403,
        )

    def test_assignment_dedup_and_repeat(self):
        self.assertIsNone(
            assign_one(
                self.e1.pk,
                self.rev.pk,
                self.qa,
            )
        )

        self.ready()

        submit_quiz(
            self.a.pk,
            self.one,
            self.answers(),
        )

        self.assertIsNone(
            assign_one(
                self.e1.pk,
                self.rev.pk,
                self.qa,
            )
        )

        repeat = assign_one(
            self.e1.pk,
            self.rev.pk,
            self.qa,
            repeat=True,
            send_email=False,
        )

        self.assertEqual(repeat.cycle, 2)

    def test_manual_review_requires_independent_trainer(self):
        r = Revision.objects.create(
            course=self.course,
            number='2.0',
            method='quiz',
            status='published',
            pass_mark=70,
        )

        q = Question.objects.create(
            revision=r,
            prompt='Explain the requirement.',
            kind='written',
            points=10,
        )

        a = assign_one(
            self.e1.pk,
            r.pk,
            self.qa,
            send_email=False,
        )

        start(a.pk, self.one)

        data = QueryDict('', mutable=True)
        data['attempt_no'] = '1'
        data[f'q_{q.pk}'] = 'A written answer'

        attempt = submit_quiz(
            a.pk,
            self.one,
            data,
        )

        self.assertEqual(attempt.status, 'review')

        self.assertFalse(
            TrainingRecord.objects.filter(
                assignment=a
            ).exists()
        )

        with self.assertRaises(ValidationError):
            grade_attempt(
                attempt.pk,
                self.one,
                {f'mark_{q.pk}': '10'},
            )

        result = grade_attempt(
            attempt.pk,
            self.trainer,
            {f'mark_{q.pk}': '8'},
        )

        self.assertEqual(result.score, 80)

        self.assertTrue(
            TrainingRecord.objects.filter(
                assignment=a,
                verified_by=self.trainer,
            ).exists()
        )

    def test_deactivation_denies_existing_session(self):
        self.client.force_login(self.one)

        Employee.objects.filter(
            pk=self.e1.pk
        ).update(active=False)

        self.assertEqual(
            self.client.get(
                reverse('dashboard')
            ).status_code,
            302,
        )

    def test_bad_file_extension_and_signature(self):
        files = [
            SimpleUploadedFile(
                'script.php',
                b'<?php',
            ),
            SimpleUploadedFile(
                'bad.pdf',
                b'<html>',
            ),
        ]

        for file in files:
            with self.assertRaises(ValidationError):
                inspect_file(file)

    def test_rate_limit(self):
        self.assertTrue(
            take_budget('test', 'one', 2)
        )

        self.assertTrue(
            take_budget('test', 'one', 2)
        )

        self.assertFalse(
            take_budget('test', 'one', 2)
        )

    def test_logout_is_post_only(self):
        self.client.force_login(self.one)

        self.assertEqual(
            self.client.get(
                reverse('logout')
            ).status_code,
            405,
        )

    def test_identity_admin_is_superuser_only(self):
        self.client.force_login(self.qa)

        response = self.client.get(
            reverse('roles')
        )

        self.assertEqual(response.status_code, 403)

    def test_outbox_deduplication(self):
        from .services import invite

        a = invite(self.a)
        b = invite(self.a)

        self.assertEqual(a.pk, b.pk)

        self.assertEqual(
            Outbox.objects.filter(
                dedupe_key=f'assignment:{self.a.pk}:initial'
            ).count(),
            1,
        )

    def test_export_owner_scope(self):
        job = ExportJob.objects.create(
            owner=self.qa,
            status='done',
        )

        self.client.force_login(self.one)

        self.assertEqual(
            self.client.get(
                reverse(
                    'export_file',
                    args=[job.pk],
                )
            ).status_code,
            403,
        )

    def test_cursor_pages_are_nonoverlapping(self):
        Employee.objects.bulk_create([
            Employee(
                code=f'CUR-{i:03}',
                name=f'Cursor {i:03}',
            )
            for i in range(30)
        ])

        self.client.force_login(self.qa)

        first = self.client.get(
            reverse('employees')
        )

        self.assertContains(
            first,
            'data-next-cursor',
        )

        cursor = first.context['next_cursor']

        second = self.client.get(
            reverse('employees'),
            {
                'cursor': cursor,
                'partial': '1',
            },
        )

        self.assertEqual(second.status_code, 200)
        self.assertNotContains(second, 'CUR-029')

    def test_import_preserves_duplicate_course_columns_and_is_idempotent(self):
        wb = Workbook()
        ws = wb.active
        ws.title = 'Employees'

        ws.append([
            'Surname, Firstname',
            'F/M',
            'Department',
            'Direct',
            'Start Date',
            'Resigned',
            'Induction',
            'In#',
            'WHS',
            'WHS',
        ])

        ws.append([
            'Example Person',
            'X',
            'Demo',
            'N',
            timezone.localdate(),
            'N',
            timezone.localdate(),
            1,
            timezone.localdate() - timedelta(days=7),
            timezone.localdate(),
        ])

        buf = BytesIO()
        wb.save(buf)

        uploaded = SimpleUploadedFile(
            'history.xlsx',
            buf.getvalue(),
        )

        p = parse_legacy(
            uploaded,
            'Employees',
        )

        self.assertEqual(p['records'], 3)

        self.assertEqual(
            apply_legacy(p, self.qa),
            (1, 3),
        )

        self.assertEqual(
            apply_legacy(p, self.qa),
            (0, 0),
        )

        self.assertFalse(
            Employee.objects.get(
                code__startswith='LEG-'
            ).active
        )

    def test_export_spreadsheet_formula_sanitisation(self):
        self.assertEqual(
            safe_cell('=1+1'),
            "'=1+1",
        )

        self.assertEqual(
            safe_cell('  @SUM(1,2)'),
            "'  @SUM(1,2)",
        )

        self.assertEqual(
            safe_cell('Normal'),
            'Normal',
        )