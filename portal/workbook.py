"""Read the exact legacy Ampec worksheet layout without altering source data."""
from collections import Counter
from datetime import date,datetime
from hashlib import sha256
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

def parsed_date(value):
    if isinstance(value,datetime): return value.date()
    if isinstance(value,date): return value
    return None

def parse_workbook(file,sheet,digest):
    file.seek(0)
    try: wb=load_workbook(file,read_only=True,data_only=True,keep_links=False)
    except Exception as exc: raise ValueError('Unable to read the workbook.') from exc
    try:
        if sheet not in wb.sheetnames or sheet not in ('Employees','Employees 20240214'): raise ValueError('Select a supported employee worksheet.')
        ws=wb[sheet]; ws.reset_dimensions(); iterator=ws.iter_rows(values_only=True)
        header=next(iterator,())
        if len(header)<9 or str(header[0]).strip()!='Surname, Firstname' or str(header[2]).strip()!='Department' or str(header[5]).strip()!='Resigned': raise ValueError('Unexpected workbook column layout.')
        courses={i:str(v).strip() for i,v in enumerate(header) if i>=6 and i!=7 and v and str(v).strip() and len(str(v))<=220}
        rows=[]; skipped=0; ambiguous=0; notes=[]; non_dates=0; states=Counter(); seen=set()
        for rownum,row in enumerate(iterator,2):
            if rownum>100000: raise ValueError('Workbook exceeds the supported row limit.')
            if len(row)<6: row=tuple(row)+(None,)*(6-len(row))
            name=str(row[0] or '').strip(); dep=str(row[2] or '').strip(); state=str(row[5] or '').strip().upper(); joined=parsed_date(row[4])
            if not name: continue
            if not dep or len(name)>200 or len(dep)>120 or state not in ('N','Y','YES','NO',''): skipped+=1;continue
            if state not in ('N','Y'): ambiguous+=1
            states[state or '(blank)']+=1
            identity=' '.join(name.casefold().split())+'|'+str(joined or '')
            code='LEG-'+sha256(identity.encode()).hexdigest()[:24].upper()
            if code in seen: notes.append(f'Row {rownum}: duplicate name/start-date identity; manual review required.');continue
            seen.add(code); history=[]
            for i,title in courses.items():
                value=row[i] if i<len(row) else None; dt=parsed_date(value)
                if dt: history.append((title,dt,f'{get_column_letter(i+1)}{rownum}'))
                elif value not in (None,''): non_dates+=1
            rows.append({'code':code,'name':name,'department':dep,'joined':joined,'legacy_status':state,'history':history})
        return {'digest':digest,'sheet':sheet,'rows':rows,'employees':len(rows),'records':sum(len(r['history']) for r in rows),'skipped':skipped,'ambiguous':ambiguous,'non_dates':non_dates,'duplicates':len(notes),'notes':notes[:30],'states':dict(states)}
    finally: wb.close();file.seek(0)

