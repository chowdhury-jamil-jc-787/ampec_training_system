import hashlib
import zipfile
from pathlib import Path
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404

OFFICE={'.docx':'word/document.xml','.pptx':'ppt/presentation.xml','.xlsx':'xl/workbook.xml'}
ALLOWED={'.pdf':'application/pdf','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation','.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','.mp4':'video/mp4','.webm':'video/webm'}

def inspect_file(f, allowed=None):
    name=Path(f.name.replace('\\','/')).name[:255]
    ext=Path(name).suffix.lower()
    if ext not in (allowed or ALLOWED): raise ValidationError('Unsupported file type.')
    if not 0<f.size<=settings.MAX_FILE_BYTES: raise ValidationError('File is empty or exceeds the upload limit.')
    f.seek(0); head=f.read(32); f.seek(0)
    if ext=='.pdf' and not head.startswith(b'%PDF-'): raise ValidationError('Invalid PDF signature.')
    if ext=='.mp4' and head[4:8]!=b'ftyp': raise ValidationError('Invalid MP4 signature.')
    if ext=='.webm' and not head.startswith(b'\x1a\x45\xdf\xa3'): raise ValidationError('Invalid WebM signature.')
    if ext in OFFICE:
        try:
            with zipfile.ZipFile(f) as z:
                entries=z.infolist(); names={x.filename for x in entries}
                if OFFICE[ext] not in names or '[Content_Types].xml' not in names or len(entries)>10000 or sum(x.file_size for x in entries)>200*1024*1024: raise ValueError
                if any('..' in Path(x.filename).parts or x.filename.startswith('/') or x.flag_bits&1 or 'vbaproject' in x.filename.lower() for x in entries): raise ValueError
        except (zipfile.BadZipFile,ValueError,RuntimeError): raise ValidationError('Invalid or unsafe Office document.')
    f.seek(0); h=hashlib.sha256()
    for chunk in f.chunks(): h.update(chunk)
    f.seek(0)
    return {'original_name':name,'sha256':h.hexdigest(),'size':f.size}

def private_response(field,name,inline=False):
    if not field: raise Http404('No file available.')
    ext=Path(name).suffix.lower()
    inline=inline and ext=='.pdf'
    try: response=FileResponse(field.open('rb'),as_attachment=not inline,filename=name,content_type=ALLOWED.get(ext,'application/octet-stream'))
    except (FileNotFoundError,OSError): raise Http404('File unavailable.')
    response['Cache-Control']='private, no-store'
    response['X-Content-Type-Options']='nosniff'
    if inline:
        response.allow_same_origin_frame=True
        response['X-Frame-Options']='SAMEORIGIN'
    return response
