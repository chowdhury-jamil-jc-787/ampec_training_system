"""Create a local development environment file, without overwriting existing secrets."""
from pathlib import Path
import secrets

root=Path(__file__).resolve().parent
path=root/'.env'
if path.exists():
    print('.env already exists; not overwritten.')
else:
    content=(root/'.env.example').read_text().replace('DJANGO_SECRET_KEY=\n','DJANGO_SECRET_KEY='+secrets.token_urlsafe(64)+'\n')
    with path.open('x',encoding='utf-8') as f: f.write(content)
    try:path.chmod(0o600)
    except OSError:pass
    print('Local .env created. SQLite is for development only; production requires MySQL.')
