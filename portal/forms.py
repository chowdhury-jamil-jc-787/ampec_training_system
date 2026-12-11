from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from .models import Department,Employee,Course,Revision,Question,Assignment,Competency,Certificate,SiteSetting

class DateInput(forms.DateInput):
    input_type='date'

class EmployeeForm(forms.ModelForm):
    access_mode = forms.ChoiceField(choices=[('none','Keep existing access / profile only'),('invite','Send password setup invitation'),('direct','Create or reset password directly')],initial='none',label='Account setup method')
    password = forms.CharField(required=False,widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}),max_length=128,help_text='Only for direct setup. Minimum 12 characters. Share through a secure channel.')
    class Meta:
        model=Employee
        fields=['code','name','email','department','designation','joined','active']
        widgets={'joined':DateInput()}
    def clean_email(self):
        email=(self.cleaned_data['email'] or '').strip().lower()
        if email and Employee.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists(): raise ValidationError('Email already belongs to another employee.')
        return email or None
    def clean(self):
        d=super().clean()
        if d.get('access_mode') in ('invite','direct') and (not d.get('email') or len(d['email'])>150 or not d.get('active')): self.add_error('email','Active login accounts require an email of at most 150 characters.')
        if self.instance.pk and self.instance.user_id and 'email' in d and d['email'] != self.instance.email: self.add_error('email','Linked email changes must be handled by the super administrator after identity verification.')
        if d.get('access_mode')=='direct':
            from django.contrib.auth.password_validation import validate_password
            from django.contrib.auth import get_user_model
            candidate=self.instance.user if self.instance.user_id else get_user_model()(username=d.get('email') or '',email=d.get('email') or '',first_name=d.get('name') or '')
            try: validate_password(d.get('password') or '',candidate)
            except ValidationError as exc:self.add_error('password',exc)
        return d

class DepartmentForm(forms.ModelForm):
    class Meta: model=Department; fields=['name','active']

class CourseForm(forms.ModelForm):
    class Meta:
        model=Course; fields=['code','title','category','description']
        widgets={'description':forms.Textarea(attrs={'rows':4})}

class RevisionForm(forms.ModelForm):
    class Meta:
        model=Revision
        fields=['number','release_date','pass_mark','max_attempts','duration','refresher_days','acknowledgement']
        widgets={'release_date':DateInput(),'acknowledgement':forms.Textarea(attrs={'rows':3})}
    def clean(self):
        data=super().clean()
        if not data.get('acknowledgement','').strip(): self.add_error('acknowledgement','An acknowledgement statement is required.')
        return data

class MaterialForm(forms.Form):
    title=forms.CharField(max_length=220)
    file=forms.FileField(help_text='PDF, DOCX, PPTX, XLSX, MP4 or WebM. Maximum configured upload size.')

class QuestionForm(forms.ModelForm):
    option_lines=forms.CharField(required=False,widget=forms.Textarea(attrs={'rows':4}),label='Answer options (one per line)')
    correct_positions=forms.CharField(required=False,label='Correct option numbers, e.g. 1 or 1,3')
    class Meta:
        model=Question; fields=['prompt','kind','points']; widgets={'prompt':forms.Textarea(attrs={'rows':3})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if self.instance.pk:
            self.initial['option_lines']='\n'.join(self.instance.options)
            self.initial['correct_positions']=','.join(str(i+1) for i in self.instance.correct)
    def clean(self):
        d=super().clean(); kind=d.get('kind')
        if not kind: return d
        options=[x.strip() for x in d.get('option_lines','').splitlines() if x.strip()]
        if kind=='boolean': options=['True','False']
        if kind=='written': d.update(options=[],correct=[]); return d
        try: correct=sorted(set(int(x.strip())-1 for x in d.get('correct_positions','').split(',') if x.strip()))
        except ValueError: correct=[]
        if not (2<=len(options)<=10) or any(len(x)>500 for x in options): self.add_error('option_lines','Enter 2–10 options of up to 500 characters each.')
        if not correct or any(i<0 or i>=len(options) for i in correct) or (kind in ('single','boolean') and len(correct)!=1): self.add_error('correct_positions','Select valid correct option numbers.')
        d.update(options=options,correct=correct); return d
    def save(self,commit=True):
        obj=super().save(commit=False); obj.options=self.cleaned_data['options']; obj.correct=self.cleaned_data['correct']
        if commit: obj.save()
        return obj

class AssignForm(forms.Form):
    revision=forms.ModelChoiceField(queryset=Revision.objects.none())
    target=forms.ChoiceField(choices=[('selected','Selected employee codes'),('department','Entire department'),('all','All active employees')])
    employee_codes=forms.CharField(required=False,widget=forms.Textarea(attrs={'rows':3}),help_text='Comma or newline separated employee codes; use the Employee directory to find codes.')
    department=forms.ModelChoiceField(queryset=Department.objects.filter(active=True),required=False)
    due=forms.DateField(required=False,widget=DateInput())
    priority=forms.ChoiceField(choices=[('normal','Normal'),('high','High')])
    required_level=forms.TypedChoiceField(choices=[(i,f'Level {i}') for i in range(2,6)],coerce=int,initial=3)
    instructions=forms.CharField(required=False,max_length=4000,widget=forms.Textarea(attrs={'rows':3}))
    repeat=forms.BooleanField(required=False,label='Allow a new cycle after previous completion or cancellation')
    send_email=forms.BooleanField(required=False,initial=True,label='Queue email invitations')
    confirm_all=forms.BooleanField(required=False,label='Confirm company-wide assignment')
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs); self.fields['revision'].queryset=Revision.objects.filter(status='published',course__archived=False).select_related('course').order_by('course__title','-id')
    def clean(self):
        d=super().clean(); target=d.get('target')
        if d.get('due') and d['due']<timezone.localdate(): self.add_error('due','Deadline cannot be in the past.')
        if target=='all' and not d.get('confirm_all'): self.add_error('confirm_all','Confirm this company-wide operation.')
        if target=='department' and not d.get('department'): self.add_error('department','Select a department.')
        if target=='selected':
            codes=list(dict.fromkeys(x.strip() for x in d.get('employee_codes','').replace('\n',',').split(',') if x.strip()))
            if not codes or len(codes)>1000: self.add_error('employee_codes','Enter 1–1000 employee codes.')
            else: d['codes']=codes
        return d

class EvidenceForm(forms.Form):
    title=forms.CharField(max_length=220)
    note=forms.CharField(max_length=4000,widget=forms.Textarea(attrs={'rows':4}),help_text='Describe attendance, competency evidence or external certification.')
    file=forms.FileField(required=False)

class CompetencyForm(forms.ModelForm):
    employee_code=forms.CharField(max_length=64,label='Employee code')
    class Meta:
        model=Competency; fields=['course','required_level','achieved_level','note']; widgets={'note':forms.Textarea(attrs={'rows':3})}
    def clean_employee_code(self):
        code=self.cleaned_data['employee_code']
        try: self.employee=Employee.objects.get(code=code)
        except Employee.DoesNotExist: raise ValidationError('Employee code not found.')
        return code
    def clean(self):
        d=super().clean()
        if d.get('achieved_level',1)>1 and not d.get('note','').strip(): self.add_error('note','Record the verification evidence for achieved competency.')
        return d

class CertificateForm(forms.ModelForm):
    employee_code=forms.CharField(max_length=64,label='Employee code')
    class Meta:
        model=Certificate; fields=['title','registration','issued','expiry','file']; widgets={'issued':DateInput(),'expiry':DateInput()}
    def clean_employee_code(self):
        try: self.employee=Employee.objects.get(code=self.cleaned_data['employee_code'])
        except Employee.DoesNotExist: raise ValidationError('Employee code not found.')
        return self.cleaned_data['employee_code']
    def clean(self):
        d=super().clean()
        if d.get('issued') and d.get('expiry') and d['expiry']<d['issued']: self.add_error('expiry','Expiry must follow issue date.')
        return d

class SettingForm(forms.ModelForm):
    class Meta: model=SiteSetting; fields=['company','portal_name','reminder_days','reminders_enabled','auto_refresher']

class ImportForm(forms.Form):
    workbook=forms.FileField(help_text='Use the original Ampec Training Record workbook (.xlsx).')
    sheet=forms.ChoiceField(choices=[('Employees','Employees'),('Employees 20240214','Employees 20240214')])
    confirm=forms.BooleanField(required=False,label='Apply import (otherwise preview only)')
