from .permissions import can,manage,review,see_records

def workspace(request):
    u=request.user
    from .models import SiteSetting, Profile
    from django.core.cache import cache
    config=cache.get('workspace_brand_v2') if u.is_authenticated else None
    if u.is_authenticated and config is None:
        config=SiteSetting.objects.filter(pk=1).values('company','portal_name').first() or {}
        cache.set('workspace_brand_v2',config,60)
    profile=Profile.objects.filter(user=u).values('name','avatar').first() if u.is_authenticated else None
    return {"profile_name":profile.get("name") if profile else "", "has_avatar":bool(profile and profile.get("avatar")),"workspace_company":config["company"] if config else "Ampec Technologies","workspace_brand":config["portal_name"] if config else "Ampec Learning",'is_manager':manage(u),'is_reviewer':review(u),'can_records':see_records(u),
            'can_courses':can(u,'change_course'),'can_employees':can(u,'add_employee'),
            'can_assign':can(u,'add_assignment'),'can_competency':can(u,'change_competency'),
            'can_certificates':can(u,'add_certificate'),'can_audit':can(u,'view_auditlog'),
            'can_settings':can(u,'change_sitesetting'),'can_queue':can(u,'view_outbox')}
