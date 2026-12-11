"""Optional fictional records for local visual testing. Never run in production."""
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from portal.models import Department,Employee,Course,Revision,Assignment,TrainingRecord,Competency

class Command(BaseCommand):
    help='Create fictional, clearly labelled dashboard data for DEBUG development only.'
    def add_arguments(self,parser):parser.add_argument('--confirm',action='store_true')
    def handle(self,*args,**opts):
        if not settings.DEBUG or not opts['confirm']:raise CommandError('Demo data requires DEBUG=1 and --confirm.')
        admin=get_user_model().objects.filter(is_superuser=True).first()
        courses=[('DEMO-01','Quality induction'),('DEMO-02','Workplace safety'),('DEMO-03','Document control'),('DEMO-04','ESD awareness')]
        deps=['Production','Quality Assurance','Purchasing','Warehouse','Sales']
        for i in range(1,25):
            dep,_=Department.objects.get_or_create(name='Demo · '+deps[(i-1)%len(deps)])
            e,_=Employee.objects.get_or_create(code=f'DEMO-{i:03}',defaults={'name':f'Demo employee {i:02}','department':dep,'active':True})
            for j,(code,title) in enumerate(courses):
                course,_=Course.objects.get_or_create(code=code,defaults={'title':'Demo · '+title,'category':'Fictional examples'})
                rev,_=Revision.objects.get_or_create(course=course,number='demo',defaults={'status':'retired','method':'ack','published_at':timezone.now()})
                n=(i*3+j)%10;status='completed' if n<6 else 'progress' if n<8 else 'assigned';due=timezone.localdate()+timedelta(days=(i+j)%15-5)
                a,new=Assignment.objects.get_or_create(employee=e,revision=rev,cycle=1,defaults={'assigned_by':admin,'status':status,'due':due,'required_level':3})
                if new and status=='completed':
                    now=timezone.now()-timedelta(days=(i+j)%12);a.completed_at=now;a.acknowledged_at=now;a.started_at=now;a.save(update_fields=['completed_at','acknowledged_at','started_at']);TrainingRecord.objects.create(assignment=a,employee_name=e.name,employee_code=e.code,course_title=course.title,document_code=course.code,revision_number='demo',method='ack',completed_at=now,acknowledged_at=now,acknowledgement='Fictional demo only — not an actual training record.')
        self.stdout.write('Fictional demo records created. Do not migrate this development database to production.')
