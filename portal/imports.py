from django.core.exceptions import ValidationError
from django.db import transaction
from .files import inspect_file
from .models import Department,Employee,LegacyRecord,AuditLog
from .workbook import parse_workbook

def parse_legacy(file,sheet):
    info=inspect_file(file,{'.xlsx'})
    try:return parse_workbook(file,sheet,info['sha256'])
    except ValueError as exc:raise ValidationError(str(exc)) from exc

@transaction.atomic
def apply_legacy(parsed,actor):
    created=0; imported=0
    for row in parsed['rows']:
        dep,_=Department.objects.get_or_create(name=row['department'])
        e,new=Employee.objects.get_or_create(code=row['code'],defaults={'name':row['name'],'department':dep,'joined':row['joined'],'active':False,'legacy_status':row['legacy_status']})
        created+=int(new)
        # Preserve imported evidence exactly, including repeated course columns. No fabricated revision or quiz result.
        for course,dt,cell in row['history']:
            _,new=LegacyRecord.objects.get_or_create(source_digest=parsed['digest'],source_sheet=parsed['sheet'],source_cell=cell,defaults={'employee':e,'course_title':course,'completed_on':dt})
            imported+=int(new)
    AuditLog.objects.create(actor=actor,action='legacy.imported',target=parsed['sheet'],details={'digest':parsed['digest'],'employees_created':created,'records_created':imported})
    return created,imported
