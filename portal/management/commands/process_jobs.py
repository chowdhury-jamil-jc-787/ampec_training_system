from django.core.management.base import BaseCommand
from portal.jobs import work
class Command(BaseCommand):
    help='Claim and process pending database-backed jobs.'
    def add_arguments(self,parser):parser.add_argument('--limit',type=int,default=30)
    def handle(self,*args,**options):self.stdout.write(f'Processed {work(max(1,min(options["limit"],100)))} jobs.')
