"""Pure rules for schedules, case grouping and read-only PJF URLs."""
import hashlib
from datetime import datetime
from urllib.parse import urljoin, urlparse, parse_qs
from zoneinfo import ZoneInfo

BASE = 'https://serviciosenlinea.pjf.gob.mx'
ZONE = 'America/Mexico_City'
TIMES = ('09:20', '19:00')
PROFILES = {'fisica': 'Persona física', 'privada': 'Persona jurídica privada'}

class ReviewError(Exception):
    pass

def due_slot(now, completed):
    local = now.astimezone(ZoneInfo(ZONE))
    # Catch up only the most recent due slot today, never replay both after an outage.
    slots = [f'{local:%Y-%m-%d}T{t}' for t in TIMES if local.strftime('%H:%M') >= t]
    if not slots or slots[-1] in completed:
        return None
    return slots[-1]

def document_url(href):
    u = urlparse(urljoin(BASE, href))
    q = parse_qs(u.query)
    if (u.scheme != 'https' or u.hostname != urlparse(BASE).hostname or u.port not in (None,443)
            or u.username or u.password or u.fragment
            or not u.path.endswith('/OrganoJurisdiccional/DescargarAcuse2')
            or q.get('tipoArchivo') not in (['1'], ['3'])
            or len(q.get('nombreArchivo', [])) != 1
            or not q['nombreArchivo'][0].lower().endswith('.pdf')):
        raise ReviewError('Documento fuera de las rutas de consulta permitidas.')
    return u.geturl()

def stable_id(*parts):
    return hashlib.sha256('\x1f'.join(str(x) for x in parts).encode()).hexdigest()

def iso_date(value):
    if not value.strip(): return None
    try: return datetime.strptime(value.strip()[:10], '%d/%m/%Y').date().isoformat()
    except ValueError: raise ReviewError('El portal mostró una fecha no reconocida.') from None

def group_rows(case_id, rows):
    groups = {}
    for row in rows:
        book = row.get('book')
        if book not in ('Principal', 'Incidental'):
            raise ReviewError('Cuaderno no identificado; no se mezclaron documentos.')
        agreement = row.get('agreement')
        if not agreement:
            raise ReviewError('Falta el acuerdo de una actuación. El paquete no está completo.')
        agreement = document_url(agreement)
        q = parse_qs(urlparse(agreement).query)
        # Same file can be linked by several promotions, independently of row numbers.
        identity = stable_id(case_id, book, q.get('idOrgano'), q['nombreArchivo'][0])
        group = groups.setdefault(identity, {'id':identity, 'caseId':case_id, 'book':book,
            'date':row['date'], 'published':row['published'], 'agreement':agreement,
            'promotions':[], 'annexes':[], 'rows':[]})
        if (group['date'],group['published']) != (row['date'],row['published']):
            raise ReviewError('Un mismo acuerdo tiene fechas contradictorias; requiere revisión.')
        group['rows'].append(row.get('number'))
        for key in ('promotions','annexes'):
            for href in row.get(key,[]):
                link = document_url(href)
                if link not in group[key]: group[key].append(link)
    return list(groups.values())
