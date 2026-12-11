"""Bounded PDF page splitting and per-learner completion certificates."""
from io import BytesIO
import hashlib
import math
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from .files import inspect_file


def pdf_reader(file):
    inspect_file(file, {'.pdf'})
    try:
        file.seek(0)
        reader = PdfReader(file, strict=False)
        if reader.is_encrypted:
            raise ValidationError('Password-protected PDFs are not supported.')
        if not 1 <= len(reader.pages) <= settings.MAX_PDF_PAGES:
            raise ValidationError(f'PDF must contain 1–{settings.MAX_PDF_PAGES} pages.')
        return reader
    except (PdfReadError, ValueError, TypeError, KeyError, RecursionError, OSError) as exc:
        raise ValidationError('Cannot read this PDF. Export a fresh PDF and try again.') from exc


def split_pdf(file, pages_per_chapter, limit=None):
    """Return (first page, last page, bytes). Remove page annotations/actions."""
    if not 1 <= pages_per_chapter <= 30:
        raise ValidationError('Choose 1–30 pages per chapter.')
    reader = pdf_reader(file)
    page_count = len(reader.pages)
    if math.ceil(page_count / pages_per_chapter) > (limit if limit is not None else settings.MAX_CHAPTERS):
        raise ValidationError('Too many chapters. Increase pages per chapter.')
    results = []
    try:
        size = 0
        for first in range(0, page_count, pages_per_chapter):
            end = min(first + pages_per_chapter, page_count)
            writer = PdfWriter()
            for page in reader.pages[first:end]:
                writer.add_page(page, excluded_keys=('/Annots','/AA','/A','/PresSteps','/B'))
            writer.add_metadata({'/Title': f'Training pages {first+1}–{end}'})
            out = BytesIO(); writer.write(out); data=out.getvalue()
            size += len(data)
            if size > settings.MAX_FILE_BYTES * 3:
                raise ValidationError('Split PDF exceeds the processing limit. Use a smaller PDF or larger chapter size.')
            results.append((first+1,end,data))
    except (PdfReadError, ValueError, TypeError, KeyError, RecursionError, OSError) as exc:
        raise ValidationError('PDF splitting failed. Export a flattened PDF and try again.') from exc
    finally:
        file.seek(0)
    return results


def make_chapters(revision, material, parts):
    from .models import Chapter
    from django.db.models import Max
    from django.db import transaction
    offset=revision.chapters.aggregate(n=Max('position'))['n'] or 0
    for i,(first,last,data) in enumerate(parts,offset+1):
        ch=Chapter(revision=revision,material=material,position=i,title=f'Chapter {i}',first_page=first,last_page=last,sha256=hashlib.sha256(data).hexdigest())
        ch.file.save(f'chapter-{i}.pdf',ContentFile(data),save=False)
        ch.save()


def certificate_pdf(assignment):
    """Append a personalised verification page to the approved uploaded design."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4,landscape
    from reportlab.lib.colors import HexColor
    from reportlab.lib.utils import simpleSplit
    from django.utils import timezone
    r=assignment.revision; record=assignment.record
    buf=BytesIO(); c=canvas.Canvas(buf,pagesize=landscape(A4)); w,h=landscape(A4)
    c.setFillColor(HexColor('#101d30'));c.rect(0,0,w,h,fill=1,stroke=0)
    c.setStrokeColor(HexColor('#e6c06b'));c.setLineWidth(2);c.rect(27,27,w-54,h-54,fill=0,stroke=1)
    c.setFillColor(HexColor('#e6c06b'));c.setFont('Helvetica-Bold',13);c.drawCentredString(w/2,h-83,'AMPEC LEARNING  /  COMPLETION RECORD')
    c.setFillColor(HexColor('#ffffff'));c.setFont('Helvetica-Bold',32);c.drawCentredString(w/2,h-137,'Certificate of completion')
    def lines(text,font,size,y,width=w-150):
        c.setFont(font,size)
        for line in simpleSplit(str(text),font,size,width)[:5]:
            c.drawCentredString(w/2,y,line);y-=size+9
        return y
    y=lines(record.employee_name,'Helvetica-Bold',26,h-204)
    c.setFillColor(HexColor('#c9d7e5'));y=lines('has successfully completed the assigned learning and assessments for','Helvetica',13,y-8)
    c.setFillColor(HexColor('#ffffff'));y=lines(record.course_title,'Helvetica-Bold',20,y-10)
    c.setFillColor(HexColor('#c9d7e5'));y=lines(f'{record.document_code}  |  Revision {record.revision_number}  |  Score: {record.score if record.score is not None else "N/A"}{"%" if record.score is not None else ""}','Helvetica',13,y-8)
    completed=timezone.localtime(record.completed_at).strftime('%d %B %Y')
    lines(f'Completed {completed}  |  Employee {record.employee_code}  |  Record TMS-{record.pk:08d}','Helvetica',12,max(80,y-10))
    c.showPage();c.save();buf.seek(0)
    writer=PdfWriter()
    with r.certificate_template.open('rb') as source:
        reader=PdfReader(source)
        for page in reader.pages: writer.add_page(page,excluded_keys=('/Annots','/AA','/A','/B'))
        writer.add_page(PdfReader(buf).pages[0]);output=BytesIO();writer.write(output)
    output.seek(0);return output
