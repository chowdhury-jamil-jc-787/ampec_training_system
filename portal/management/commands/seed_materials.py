import json
from datetime import date
from pathlib import Path
from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from portal.models import Course,Revision,Material
from portal.files import inspect_file
from portal.chapter_pdf import split_pdf,make_chapters

class Command(BaseCommand):
    help='Import the five supplied documents into private, unpublished draft revisions for QA review.'
    def handle(self,*args,**opts):
        root=settings.BASE_DIR/'seed_materials';manifest=json.loads((root/'manifest.json').read_text())
        for item in manifest:
            with transaction.atomic():
                c,_=Course.objects.get_or_create(code=item['code'],defaults={'title':item['title'],'category':item['category'],'description':item.get('qa_notes','Original Ampec training material. QA must review the training method, applicable competency level and document metadata before publication.')})
                r,created=Revision.objects.get_or_create(course=c,number=item['revision'],defaults={'release_date':date.fromisoformat(item['release_date']) if item['release_date'] else timezone.localdate(),'method':'chapters'})
                if r.status!='draft':self.stdout.write(f'{c.code}: already controlled; skipped');continue
                names=[(item['filename'],item['original_name'],'Original training document')]
                if item.get('preview') and (root/item['preview']).exists():names.append((item['preview'],item['preview'],'PDF reading copy — verify against original'))
                for source,name,title in names:
                    if r.materials.filter(original_name=name).exists():continue
                    with (root/source).open('rb') as f:
                        upload=File(f,name=name);meta=inspect_file(upload)
                        parts=split_pdf(upload,3) if name.lower().endswith('.pdf') else []
                        material=Material.objects.create(revision=r,title=title,file=upload,**meta)
                        if parts:make_chapters(r,material,parts)
                self.stdout.write(f'{c.code}: draft ready; QA review required.' + (' Release date unverified; replace placeholder date.' if not item['release_date'] else ''))
