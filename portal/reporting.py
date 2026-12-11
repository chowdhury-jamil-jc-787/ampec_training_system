from django.db.models import Q
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.core.files import File
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from tempfile import SpooledTemporaryFile
from .models import TrainingRecord,LegacyRecord

def record_query(filters):
    qs=TrainingRecord.objects.select_related('assignment__employee__department')
    q=str(filters.get('q',''))[:150]
    if q: qs=qs.filter(Q(employee_name__icontains=q)|Q(employee_code__icontains=q)|Q(course_title__icontains=q)|Q(document_code__icontains=q))
    department=str(filters.get('department',''))
    if department.isdigit(): qs=qs.filter(assignment__employee__department_id=int(department))
    return qs

def safe_cell(value):
    if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@','\t','\r','\n')): return "'"+value
    return value

def generate_export(job):
    from .permissions import see_records
    if not see_records(job.owner) or not job.owner.is_active: raise ValidationError('Export permission revoked.')
    qs=record_query(job.filters)
    if qs.count()>250000: raise ValidationError("Narrow your export filters to at most 250,000 records.")
    wb=Workbook(write_only=True); ws=wb.create_sheet('Verified records')
    from openpyxl.cell import WriteOnlyCell
    def header(sheet,values):
        cells=[]
        for value in values:
            c=WriteOnlyCell(sheet,value=value);c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='173E72');c.alignment=Alignment(horizontal='center');cells.append(c)
        sheet.append(cells)
    ws.freeze_panes='A2'
    header(ws,['Employee code','Employee name','Department (current)','Document code','Training','Revision','Method','Completed (local time)','Score %','Attempt','Acknowledged (local time)'])
    matrix_data={}
    matrix_courses={}
    for r in qs.order_by('id').iterator(chunk_size=1000):
        key=(r.employee_code,r.employee_name)
        matrix_courses[r.document_code]=r.course_title
        day=timezone.localtime(r.completed_at).date().isoformat()
        entries=matrix_data.setdefault(key,{})
        if day>entries.get(r.document_code,''):entries[r.document_code]=day
        ws.append([safe_cell(v) for v in [r.employee_code,r.employee_name,str(r.assignment.employee.department or ''),r.document_code,r.course_title,r.revision_number,r.get_method_display(),timezone.localtime(r.completed_at).strftime('%Y-%m-%d %H:%M:%S %z'),r.score,r.attempt_number,timezone.localtime(r.acknowledged_at).strftime('%Y-%m-%d %H:%M:%S %z') if r.acknowledged_at else None]])
    legacy=wb.create_sheet('Imported history'); legacy.freeze_panes='A2';header(legacy,['Employee code','Employee','Course (source title)','Completion date','Source sheet','Source cell'])
    lq=LegacyRecord.objects.select_related('employee')
    q=str(job.filters.get('q',''))[:150]; department=str(job.filters.get('department',''))
    if q: lq=lq.filter(Q(employee__name__icontains=q)|Q(employee__code__icontains=q)|Q(course_title__icontains=q))
    if department.isdigit(): lq=lq.filter(employee__department_id=int(department))
    if lq.count()>250000: raise ValidationError('Narrow your historical export filters to at most 250,000 records.')
    for r in lq.order_by('id').iterator(chunk_size=1000): legacy.append([safe_cell(v) for v in [r.employee.code,r.employee.name,r.course_title,r.completed_on.isoformat(),r.source_sheet,r.source_cell]])
    matrix=wb.create_sheet('Training matrix');matrix.freeze_panes='C2'
    codes=sorted(matrix_courses)
    # Excel has 16,384 columns; preserve the full normalised record sheet even if the matrix is too wide.
    if len(codes)<=16000 and len(codes)*len(matrix_data)<=1000000:
        header(matrix,['Employee code','Employee']+[safe_cell(c+' · '+matrix_courses[c]) for c in codes])
        for (code,name),entries in sorted(matrix_data.items()):matrix.append([safe_cell(code),safe_cell(name)]+[entries.get(c,'') for c in codes])
    else: matrix.append(['Matrix exceeds safe export limits. Use the Verified records worksheet or narrower filters.'])
    with SpooledTemporaryFile(max_size=8*1024*1024) as f:
        wb.save(f);f.seek(0);job.file.save('training-records.xlsx',File(f),save=False)
    job.status='done';job.completed_at=timezone.now();job.save(update_fields=['file','status','completed_at'])
