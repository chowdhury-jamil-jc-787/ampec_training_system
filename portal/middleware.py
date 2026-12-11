from django.utils.cache import patch_cache_control

class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
    def __call__(self, request):
        response = self.get_response(request)
        response['Content-Security-Policy'] = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'self'; "
            "form-action 'self'; frame-ancestors " + ("'self'" if getattr(response,'allow_same_origin_frame',False) else "'none'"))
        response['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if not request.path.startswith('/static/'):
            patch_cache_control(response, private=True, no_store=True, no_cache=True, must_revalidate=True)
        return response

class ActiveEmployeeMiddleware:
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):
        u=request.user
        if u.is_authenticated and not u.is_superuser and hasattr(u,'employee') and not u.employee.active:
            from django.contrib.auth import logout
            from django.shortcuts import redirect
            logout(request)
            return redirect('login')
        return self.get_response(request)
