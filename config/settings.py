from pathlib import Path
import os
import secrets
from urllib.parse import urlsplit
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env', override=False)

def flag(name, default=False):
    return os.environ.get(name, '1' if default else '0').lower() in ('1', 'true', 'yes', 'on')

def items(name, default=''):
    return [v.strip() for v in os.environ.get(name, default).split(',') if v.strip()]

DEBUG = flag('DJANGO_DEBUG')
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY') or ('django-insecure-local-only-change-me-' + secrets.token_urlsafe(32) if DEBUG else '')
if not DEBUG and (len(SECRET_KEY) < 50 or SECRET_KEY.startswith('django-insecure-')):
    raise ImproperlyConfigured('Set a strong DJANGO_SECRET_KEY in production.')
ALLOWED_HOSTS = items('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1' if DEBUG else '')
if not ALLOWED_HOSTS or '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured('Explicit DJANGO_ALLOWED_HOSTS are required.')
CSRF_TRUSTED_ORIGINS = items('DJANGO_CSRF_TRUSTED_ORIGINS')
SITE_URL = os.environ.get('SITE_URL', 'http://127.0.0.1:8000' if DEBUG else '').rstrip('/')
site = urlsplit(SITE_URL)
if site.scheme not in ('http','https') or not site.hostname or site.username or site.path or site.query or site.fragment or (not DEBUG and site.scheme != 'https'):
    raise ImproperlyConfigured('SITE_URL must be an origin; production requires HTTPS.')
if not DEBUG and site.hostname not in ALLOWED_HOSTS:
    raise ImproperlyConfigured('SITE_URL hostname must be in DJANGO_ALLOWED_HOSTS.')
INSTALLED_APPS = [
    'django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
    'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles',
    'portal.apps.PortalConfig',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware', 'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware', 'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware', 'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware', 'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'portal.middleware.SecurityHeadersMiddleware', 'portal.middleware.ActiveEmployeeMiddleware',
]
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{'BACKEND':'django.template.backends.django.DjangoTemplates', 'DIRS':[BASE_DIR/'templates'], 'APP_DIRS':True,
    'OPTIONS':{'context_processors':['django.template.context_processors.request','django.contrib.auth.context_processors.auth',
    'django.contrib.messages.context_processors.messages','portal.context.workspace']}}]
WSGI_APPLICATION = 'config.wsgi.application'
DB_ENGINE = os.environ.get('DB_ENGINE', 'sqlite' if DEBUG else 'mysql').strip().lower()
if DB_ENGINE == 'sqlite' and DEBUG:
    DATABASES = {'default': {'ENGINE':'django.db.backends.sqlite3','NAME':BASE_DIR/'dev.sqlite3'}}
elif DB_ENGINE == 'mysql':
    DATABASES = {'default': {'ENGINE':'django.db.backends.mysql','NAME':os.environ.get('DB_NAME',''), 'USER':os.environ.get('DB_USER',''),
        'PASSWORD':os.environ.get('DB_PASSWORD',''), 'HOST':os.environ.get('DB_HOST','localhost'),'PORT':os.environ.get('DB_PORT','3306'),
        'CONN_MAX_AGE':int(os.environ.get('DB_CONN_MAX_AGE','60')), 'CONN_HEALTH_CHECKS':True,
        'OPTIONS':{'charset':'utf8mb4','init_command':"SET SESSION sql_mode='STRICT_TRANS_TABLES', SESSION default_storage_engine='InnoDB'", 'isolation_level':'read committed'}}}
    if not all(DATABASES['default'][k] for k in ('NAME','USER','PASSWORD')):
        raise ImproperlyConfigured('DB_NAME, DB_USER and DB_PASSWORD must be set.')
else:
    raise ImproperlyConfigured('MySQL is required in production; SQLite is local development only.')
AUTH_PASSWORD_VALIDATORS = [
    {'NAME':'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME':'django.contrib.auth.password_validation.MinimumLengthValidator','OPTIONS':{'min_length':12}},
    {'NAME':'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME':'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
PASSWORD_HASHERS = ['django.contrib.auth.hashers.Argon2PasswordHasher','django.contrib.auth.hashers.PBKDF2PasswordHasher','django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher']
LANGUAGE_CODE = 'en-au'
TIME_ZONE = os.environ.get('TIME_ZONE','Australia/Sydney')
USE_I18N = True
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR/'staticfiles'
STATICFILES_DIRS = [BASE_DIR/'static']
STORAGES = {'default': {'BACKEND':'django.core.files.storage.FileSystemStorage','OPTIONS':{'location':os.environ.get('PRIVATE_MEDIA_ROOT') or str(BASE_DIR/'private_media'),'base_url':None}},
    'staticfiles': {'BACKEND':'whitenoise.storage.CompressedManifestStaticFilesStorage' if not DEBUG else 'django.contrib.staticfiles.storage.StaticFilesStorage'}}
MEDIA_ROOT = Path(os.environ.get('PRIVATE_MEDIA_ROOT') or BASE_DIR/'private_media')
# Never mount MEDIA_ROOT at a web URL. Access is through permission-checked views.
MEDIA_URL = '/private-not-served/'
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
FILE_UPLOAD_MAX_MEMORY_SIZE = 2*1024*1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 2*1024*1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 3000
DATA_UPLOAD_MAX_NUMBER_FILES = 12
MAX_FILE_BYTES = int(os.environ.get('MAX_FILE_BYTES',str(50*1024*1024)))
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_AGE = 8*60*60
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = 'Lax'
PASSWORD_RESET_TIMEOUT = 60*60*24
SECURE_SSL_REDIRECT = flag('SECURE_SSL_REDIRECT',not DEBUG)
SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS','0' if DEBUG else '31536000'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = flag('SECURE_HSTS_INCLUDE_SUBDOMAINS')
SECURE_HSTS_PRELOAD = flag('SECURE_HSTS_PRELOAD')
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
if flag('TRUST_PROXY_HTTPS'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO','https')
CACHE_URL = os.environ.get('CACHE_URL','')
if CACHE_URL:
    CACHES = {'default':{'BACKEND':'django.core.cache.backends.redis.RedisCache','LOCATION':CACHE_URL,'TIMEOUT':60}}
else:
    CACHES = {'default':{'BACKEND':'django.core.cache.backends.locmem.LocMemCache','LOCATION':'ampec-tms','TIMEOUT':60}}
# Database-backed sessions are shared by Passenger workers; optional Redis only caches them.
SESSION_ENGINE = 'django.contrib.sessions.backends.cached_db' if CACHE_URL else 'django.contrib.sessions.backends.db'
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND','django.core.mail.backends.console.EmailBackend' if DEBUG else 'django.core.mail.backends.smtp.EmailBackend')
EMAIL_HOST = os.environ.get('EMAIL_HOST','localhost')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT','587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER','')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD','')
EMAIL_USE_TLS = flag('EMAIL_USE_TLS',not DEBUG)
EMAIL_USE_SSL = flag('EMAIL_USE_SSL')
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured('Choose SMTP TLS or SSL, not both.')
EMAIL_TIMEOUT = 20
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL','training@example.com')
LOGGING = {'version':1,'disable_existing_loggers':False,'handlers':{'console':{'class':'logging.StreamHandler'}},
    'root':{'handlers':['console'],'level':'WARNING'}}

# Bounded document processing and private avatar storage.
MAX_PDF_PAGES = int(os.environ.get('MAX_PDF_PAGES', '250'))
MAX_CHAPTERS = 100
MAX_AVATAR_BYTES = 5 * 1024 * 1024
# Allow long uploads to be streamed to a temporary file; form data stays bounded.
DATA_UPLOAD_MAX_NUMBER_FILES = 12
