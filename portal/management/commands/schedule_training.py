from django.core.management.base import BaseCommand
from portal.jobs import schedule
class Command(BaseCommand):
    help='Queue deadline reminders and opt-in recurring training.'
    def handle(self,*args,**options):schedule();self.stdout.write('Training schedule checked.')
