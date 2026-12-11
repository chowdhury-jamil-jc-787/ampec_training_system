from django.contrib.auth.models import Group,Permission
from django.core.management.base import BaseCommand
from portal.permissions import ROLE_QA,ROLE_TRAINER,ROLE_LEARNER
class Command(BaseCommand):
    help='Create application permission groups. Re-running restores these groups to their baseline permission sets.'
    def handle(self,*args,**options):
        roles={ROLE_QA:['add_employee','change_employee','view_employee','change_course','add_course','view_course','add_assignment','view_assignment','change_attempt','add_trainingrecord','view_trainingrecord','change_competency','add_certificate','view_auditlog','view_outbox'],ROLE_TRAINER:['view_assignment','change_attempt','add_trainingrecord'],ROLE_LEARNER:[]}
        for name,codes in roles.items():
            group,_=Group.objects.get_or_create(name=name);group.permissions.set(Permission.objects.filter(content_type__app_label='portal',codename__in=codes));self.stdout.write(f'{name}: {len(codes)} permissions')
