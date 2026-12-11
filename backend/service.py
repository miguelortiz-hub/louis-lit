"""Private Louis Lit control panel, scheduler and single review queue.

Bind the container to remote loopback and access it through SSH forwarding.
Never expose this service directly to the Internet.
"""
import hashlib, io, json, os, pathlib, re, secrets, sqlite3, threading, time, urllib.request
from urllib.parse import urlparse,parse_qs
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from core import ReviewError, ZONE, TIMES, PROFILES, due_slot, stable_id
from portal import Portal
from recipients import Recipients,RecipientError

DATA=pathlib.Path(os.environ.get('EL_FEDERAL_PJF_DATA','/data'))
TELEGRAM=pathlib.Path(os.environ.get('EL_FEDERAL_TELEGRAM_DATA','/telegram'))
SECRETS=pathlib.Path(os.environ.get('EL_FEDERAL_PJF_SECRETS','/secrets'))
TOKEN=pathlib.Path(os.environ.get('EL_FEDERAL_TELEGRAM_TOKEN','/run/secrets/telegram-token'))
WEB=pathlib.Path(__file__).parent/'web'
LOCK=threading.Lock()
CSRF=secrets.token_urlsafe(32)

def now(): return datetime.now(timezone.utc).isoformat()
def read(path,default=None):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError: return {} if default is None else default
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    with open(temp,'w',encoding='utf-8') as f:
        os.chmod(temp,0o600); json.dump(value,f,ensure_ascii=False)
    os.replace(temp,path)
@contextmanager
def db():
    c=sqlite3.connect(DATA/'records.sqlite',timeout=30)
    c.execute('CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, status TEXT, changed TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY,number TEXT,court TEXT,type TEXT,party TEXT,profiles TEXT,updated TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS bundles (id TEXT PRIMARY KEY,case_id TEXT,book TEXT,date TEXT,published TEXT,fingerprint TEXT,path TEXT,pages INTEGER,promotions INTEGER,annexes INTEGER,profiles TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS case_labels (case_id TEXT PRIMARY KEY,client TEXT,title TEXT)')
    c.commit()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally: c.close()
def meta_get(key,default=None):
    with db() as c: r=c.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
    return json.loads(r[0]) if r else default
def meta_set(key,value):
    with db() as c: c.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',(key,json.dumps(value)))
def settings():
    return read(DATA/'settings.json',{'enabled':False,'verified':False,'zone':ZONE,'times':list(TIMES)})
def status(**values):
    s=read(DATA/'status.json'); s.update(values); s['updatedAt']=now()
    write(DATA/'status.json',s)
    cfg=settings()
    write(TELEGRAM/'pjf-status.json',{'verified':cfg['verified'],'scheduled':cfg['enabled'],
        'busy':values.get('busy',s.get('busy',False)), 'lastCheck':s.get('lastComplete'),
        'message':s.get('message',''), 'times':list(TIMES), 'zone':ZONE})
def recipient():
    state=read(TELEGRAM/'state.json')
    if not state.get('owner') or not str(state['owner']).isdigit():
        raise ReviewError('Todavía no hay una cuenta administradora vinculada a Telegram.')
    if not state.get('active'): raise ReviewError('La recepción de Telegram está pausada. Envía /reanudar al bot.')
    return str(state['owner'])

def directory():
    repo=Recipients(DATA/'recipients.sqlite');repo.bootstrap(read(TELEGRAM/'state.json').get('owner'));return repo
def case_key(record):return urlparse(record['detail']).path.rstrip('/').rsplit('/',1)[-1]
def catalog(record,profile,case_id=None):
    identity=case_id or case_key(record)
    with db() as c:
        old=c.execute('SELECT profiles FROM cases WHERE id=?',(identity,)).fetchone()
        profiles=set(json.loads(old[0]) if old else []);profiles.add(profile)
        if profile in PROFILES:profiles.discard('por verificar')
        c.execute('INSERT OR REPLACE INTO cases VALUES (?,?,?,?,?,?,?)',(identity,record['number'],record['court'],record.get('type',''),record.get('party',''),json.dumps(sorted(profiles)),now()))
    return identity
def index_bundle(group,record,file,pages,fingerprint,profiles):
    with db() as c:c.execute('INSERT OR REPLACE INTO bundles VALUES (?,?,?,?,?,?,?,?,?,?,?)',
        (group['id'],group['caseId'],group['book'],group['date'],group['published'],fingerprint,str(file.relative_to(DATA)),pages,len(group['promotions']),len(group['annexes']),json.dumps(profiles)))
def app_data():
    repo=directory();state=read(TELEGRAM/'state.json')
    with db() as c:
        c.row_factory=sqlite3.Row
        cases=[dict(r) for r in c.execute("SELECT cases.*,COALESCE(l.client,'') AS client,COALESCE(l.title,'') AS title FROM cases LEFT JOIN case_labels l ON l.case_id=cases.id ORDER BY updated DESC,number")]
        bundles=[dict(r) for r in c.execute('SELECT id,case_id,book,date,published,pages,promotions,annexes,profiles FROM bundles ORDER BY published DESC,date DESC')]
    for row in cases:
        row['profiles']=json.loads(row['profiles']);row['audience']=repo.audience('case:'+row['id'])
    for row in bundles:row['profiles']=json.loads(row['profiles'])
    return {'cases':cases,'bundles':bundles,'contacts':repo.contacts(state.get('active',False)),'general':repo.audience('global')}

def save_case_label(identity,client,title):
    allowed_scope('case:'+str(identity))
    if not all(isinstance(x,str) and len(x)<=160 and not any(ord(c)<32 for c in x) for x in (client,title)):
        raise RecipientError('El cliente y el nombre admiten hasta 160 caracteres, en una sola línea.')
    with db() as c:c.execute('INSERT OR REPLACE INTO case_labels VALUES (?,?,?)',(identity,client.strip(),title.strip()))

def bundle_file(identity,original=None):
    with db() as c:r=c.execute('SELECT path FROM bundles WHERE id=?',(identity,)).fetchone()
    if not r:raise FileNotFoundError()
    root=(DATA/'documents').resolve();file=(DATA/r[0]).resolve()
    if not file.is_relative_to(root) or not file.is_file():raise FileNotFoundError()
    if original is not None:
        manifest=read(file.parent/'manifest.json')
        if not re.fullmatch(r'(promocion|anexo|acuerdo)-\d{3,}-[a-f0-9]{12}\.pdf',original):raise FileNotFoundError()
        if original not in [x.get('file') for x in manifest.get('originals',[])]:raise FileNotFoundError()
        candidate=(file.parent/original).resolve()
        if candidate.parent!=file.parent or not candidate.is_file():raise FileNotFoundError()
        file=candidate
    return file

def case_documents(identity):
    allowed_scope('case:'+str(identity))
    with db() as c:
        c.row_factory=sqlite3.Row
        bundles=[dict(r) for r in c.execute('SELECT id,book,date,published,pages,promotions,annexes FROM bundles WHERE case_id=?',(identity,))]
    for item in bundles:
        item['originals']=[];item['available']=False
        try:
            file=bundle_file(item['id']);item['available']=True
            for original in read(file.parent/'manifest.json').get('originals',[]):
                bundle_file(item['id'],original['file'])
                item['originals'].append({k:original[k] for k in ('kind','file','pages','from')})
        except (OSError,KeyError,ValueError):pass
    return {'id':identity,'bundles':bundles}
def allowed_scope(scope):
    if scope=='global':return scope
    if not isinstance(scope,str) or not scope.startswith('case:'):raise RecipientError('Lista no válida.')
    with db() as c:
        if not c.execute('SELECT 1 FROM cases WHERE id=?',(scope[5:],)).fetchone():raise RecipientError('El expediente no está registrado en la app.')
    return scope

def telegram(method, fields, pdf=None):
    token=TOKEN.read_text().strip()
    if pdf is None:
        data=json.dumps(fields).encode(); headers={'Content-Type':'application/json'}
    else:
        boundary='Federal'+secrets.token_hex(16); chunks=[]
        for key,value in fields.items():
            chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode(),str(value).encode(),b'\r\n'])
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="Louis-Lit.pdf"\r\nContent-Type: application/pdf\r\n\r\n'.encode(),pdf,b'\r\n',f'--{boundary}--\r\n'.encode()])
        data=b''.join(chunks); headers={'Content-Type':'multipart/form-data; boundary='+boundary}
    try:
        request=urllib.request.Request('https://api.telegram.org/bot'+token+'/'+method,data=data,headers=headers)
        with urllib.request.urlopen(request,timeout=90) as response: result=json.load(response)
        if not result.get('ok'): raise ValueError()
    except Exception:
        raise ReviewError('No se pudo confirmar el envío a Telegram; no se repetirá automáticamente.') from None

def deliver_once(identity, caption, pdf=None):
    return deliver_chat(identity,caption,recipient(),pdf)
def deliver_chat(identity,caption,chat,pdf=None):
    identity=stable_id(identity,chat)
    with db() as c:
        if c.execute('SELECT 1 FROM deliveries WHERE id=?',(identity,)).fetchone(): return False
        # Persist before network I/O. Unknown delivery stays visible and is never auto-retried.
        c.execute('INSERT INTO deliveries VALUES (?,?,?)',(identity,'sending',now()))
    try:
        if pdf: telegram('sendDocument',{'chat_id':chat,'caption':caption},pdf)
        else: telegram('sendMessage',{'chat_id':chat,'text':caption})
    except Exception:
        with db() as c: c.execute('UPDATE deliveries SET status=? WHERE id=?',('unknown',identity))
        raise
    with db() as c: c.execute('UPDATE deliveries SET status=? WHERE id=?',('sent',identity))
    return True

def deliver_case(identity,caption,case_id,pdf=None):
    repo=directory();scope='case:'+case_id if case_id else 'global';sent=0;failed=0
    targets=repo.resolve(scope,read(TELEGRAM/'state.json').get('active',False))
    for chat in targets:
        # Re-check immediately before each send so removed/revoked recipients don't get later sends.
        if chat not in repo.resolve(scope,read(TELEGRAM/'state.json').get('active',False)):continue
        try:sent+=int(deliver_chat(identity,caption,chat,pdf))
        except ReviewError:failed+=1
    return sent,failed

def process_recipient_events():
    folder=TELEGRAM/'recipient-events'
    if not folder.exists():return
    repo=directory()
    for path in sorted(folder.glob('*.json'))[:50]:
        if not re.fullmatch(r'\d+\.json',path.name) or path.is_symlink():continue
        try:
            if path.stat().st_size>4096:continue
            result=repo.event(read(path))
            if result:
                fields={'chat_id':result['chat'],'text':result['text'],'reply_markup':result['reply_markup']}
                try:telegram('sendMessage',fields)
                except ReviewError:pass  # User can repeat /start or /estado; linking itself is committed.
            path.unlink()
        except (RecipientError,ValueError,KeyError):
            path.unlink()

def package(portal,group,record):
    from pypdf import PdfReader,PdfWriter
    folder=DATA/'documents'/group['caseId']/group['book']/group['id']
    folder.mkdir(parents=True,exist_ok=True)
    writer=PdfWriter(); manifests=[]; hashes=[]
    # Preserve each promotion/annex in full, then exactly one linked agreement.
    for kind,links in [('promocion',group['promotions']),('anexo',group['annexes']),('acuerdo',[group['agreement']])]:
        for index,url in enumerate(links,1):
            data=portal.download(url); digest=hashlib.sha256(data).hexdigest()
            reader=PdfReader(io.BytesIO(data),strict=True)
            if reader.is_encrypted or not len(reader.pages): raise ReviewError('PDF cifrado o sin páginas; paquete incompleto.')
            filename=f'{kind}-{index:03d}-{digest[:12]}.pdf'
            path=folder/filename
            if not path.exists(): path.write_bytes(data); os.chmod(path,0o600)
            start=len(writer.pages)+1
            for page in reader.pages: writer.add_page(page)
            writer.add_outline_item(f'{kind.title()} {index}',start-1)
            manifests.append({'kind':kind,'file':filename,'sha256':digest,'pages':len(reader.pages),'from':start})
            hashes.append(digest)
    result=io.BytesIO(); writer.write(result); pdf=result.getvalue()
    if len(pdf)>45*1024*1024: raise ReviewError('El PDF integrado excede el tamaño de envío; los originales se conservaron.')
    check=PdfReader(io.BytesIO(pdf),strict=True)
    if len(check.pages)!=sum(x['pages'] for x in manifests): raise ReviewError('El PDF integrado no pasó la comprobación de páginas.')
    fingerprint=stable_id(group['id'],*hashes)
    write(folder/'manifest.json',{'number':record['number'],'court':record['court'],**group,'originals':manifests,'fingerprint':fingerprint})
    merged=folder/(fingerprint[:24]+'.pdf'); merged.write_bytes(pdf); os.chmod(merged,0o600)
    return fingerprint,merged,len(check.pages)

def review(mode):
    credentials=read(SECRETS/'pjf.json')
    if not credentials.get('username') or not credentials.get('password'): raise ReviewError('Guarda primero el acceso al portal.')
    status(busy=True,message='Iniciando sesión en los dos perfiles del PJF…',profiles={})
    directory()  # Keep admin identity, but pausing the admin must not stop other recipients.
    previous=meta_get('lastComplete')
    if mode!='verify' and previous and (datetime.now(timezone.utc)-datetime.fromisoformat(previous)).total_seconds()>7*86400:
        raise ReviewError('Han pasado más de siete días desde la última revisión. Hace falta recuperar el periodo faltante antes de reactivar avisos.')
    prepared_by_id={}; blocked=[]; notices={}; unique_cases=set(); profiles={};unmatched=0
    for profile,label in PROFILES.items():
        status(message=f'Consultando {label}…')
        # Separate fresh contexts: a selected profile must never silently leak into another review.
        with Portal(credentials,profile) as portal:
            if mode=='catalog':
                for record in portal.inventory():catalog(record,profile)
                meta_set('catalog-day:'+profile,now()[:10])
            pending=portal.pending()
            recent=portal.recent()
            cases={}
            for row in recent:
                catalog(row,profile)
                if row['detail'] not in cases: cases[row['detail']]={'record':row,'dates':set()}
                cases[row['detail']]['dates'].add(row['date'])
            profiles[profile]={'label':label,'checked':True,'recentCases':len(cases),'pendingCount':len(pending)}
            status(profiles=profiles)
            if mode in ('verify','catalog'): continue
            if pending:
                for cells in pending:
                    # Match number AND court. Never route an unmatched case to a broader audience.
                    with db() as c:matches=c.execute('SELECT id FROM cases WHERE number=? AND court=?',(cells[0],cells[3] if len(cells)>3 else '')).fetchall()
                    if len(matches)!=1:
                        unmatched+=1
                        continue
                    key=stable_id('pending',json.dumps(cells,ensure_ascii=False))
                    notices[key]=(matches[0][0],'Louis Lit · '+cells[0]+'\nHay una notificación electrónica pendiente. Revísala personalmente en el portal. No se aceptó ni se abrió el acuerdo bloqueado.')
            for item in cases.values():
                record=item['record']; unique_cases.add(record['detail']); result=portal.case(record)
                if result['blocked']:
                    blocked.append({'number':record['number'],'profile':label})
                    key=stable_id('blocked',record['detail'],sorted(item['dates']))
                    notices[key]=(case_key(record),f"Louis Lit · {record['number']}\nNo se pudo confirmar el acceso sin notificaciones pendientes. El acuerdo no se abrió. Revisa personalmente el portal.")
                    continue
                for group in result['groups']:
                    if group['date'] not in item['dates']: continue
                    status(message=f"Integrando {record['number']} · {group['book']} · {label}…")
                    fingerprint,file,pages=package(portal,group,record)
                    catalog(record,profile,group['caseId'])
                    if fingerprint in prepared_by_id:
                        prepared_by_id[fingerprint]['profiles'].append(label)
                    else:
                        prepared_by_id[fingerprint]={'record':record,'group':group,'file':file,'pages':pages,'profiles':[label]}
    cfg=settings(); cfg['verified']=True; write(DATA/'settings.json',cfg)
    if mode in ('verify','catalog'):
        status(busy=False,message='Acceso y catálogo comprobados en persona física y jurídica privada.')
        return
    # Only claim a completed review after both requested profiles were checked.
    notice_failed=0
    if unmatched:
        try:deliver_once(stable_id('unmatched-notices',now()[:10]),'Louis Lit · Hay notificaciones electrónicas pendientes que requieren revisar su expediente en el portal. No se abrieron acuerdos ni se aceptaron notificaciones. Este aviso se envía únicamente a tu cuenta administradora.')
        except ReviewError:notice_failed+=1
    for identity,(notice_case,notice) in notices.items():
        _,failed=deliver_case(identity,notice,notice_case);notice_failed+=failed
    initialized=meta_get('baseline',False); sent=0;failed=notice_failed
    ordered=sorted(prepared_by_id.items(),key=lambda pair:(pair[1]['group']['date'] or '',pair[1]['group']['published'] or ''),reverse=True)
    for index,(fingerprint,item) in enumerate(ordered):
        record,group=item['record'],item['group']; old=meta_get('group:'+group['id'])
        index_bundle(group,record,item['file'],item['pages'],fingerprint,item['profiles'])
        if (initialized and old!=fingerprint) or (not initialized and index==0):
            caption=(f"Louis Lit · {'Prueba de conexión' if not initialized else 'Novedad'}\n"
                f"Expediente {record['number']} · {group['book']}\n{record['court']}\n"
                f"Perfil: {', '.join(item['profiles'])}\nAcuerdo: {group['date']} · Publicación: {group['published']}\n"
                f"{len(group['promotions'])} promociones, {len(group['annexes'])} anexos separados y 1 acuerdo. {item['pages']} páginas.")
            delivered,unconfirmed=deliver_case(fingerprint,caption[:1000],group['caseId'],item['file'].read_bytes())
            sent+=delivered;failed+=unconfirmed
        meta_set('group:'+group['id'],fingerprint)
    if not initialized and not ordered:
        deliver_case(stable_id('initial-no-documents',now()[:10]),'Louis Lit · Ambos perfiles del PJF consultados. No hubo paquetes accesibles para la prueba de PDF. Las notificaciones personales no se aceptan automáticamente.',None)
    finished=now(); meta_set('baseline',True); meta_set('lastComplete',finished)
    status(busy=False,message=f'Revisión de ambos perfiles terminada: {len(ordered)} paquetes comprobados, {sent} envíos confirmados y {failed} sin confirmar.',
        lastComplete=finished,prepared=len(ordered),sent=sent,blocked=blocked,recentCases=len(unique_cases),
        profiles=profiles,scope='Acuerdos recientes de persona física y jurídica privada; ventana anunciada de siete días naturales.',pdfVerified=bool(ordered))

def start_job(mode):
    if not LOCK.acquire(blocking=False): return False
    def work():
        try: review(mode)
        except ReviewError as e: status(busy=False,message=str(e),lastError=now())
        except Exception: status(busy=False,message='No se completó la revisión. El portal cambió o hubo un fallo de conexión; no se enviaron paquetes incompletos.',lastError=now())
        finally: LOCK.release()
    threading.Thread(target=work,daemon=True).start()
    return True

def scheduler():
    while True:
        try:
            cfg=settings()
            request=read(TELEGRAM/'review-request.json')
            if request.get('id') and request['id']!=meta_get('lastRequest'):
                if start_job('review'): meta_set('lastRequest',request['id'])
            if cfg['enabled']:
                completed=meta_get('slots',[])
                slot=due_slot(datetime.now(timezone.utc),completed)
                if slot and not LOCK.locked():
                    meta_set('slots',(completed+[slot])[-60:])
                    start_job('review')
        except Exception:
            # Do not dump credentials, request URLs or legal material into container logs.
            pass
        time.sleep(15)

def recipient_worker():
    while True:
        try:process_recipient_events()
        except Exception:pass
        time.sleep(3)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def reply(self,code,value,ctype='application/json; charset=utf-8'):
        data=json.dumps(value,ensure_ascii=False).encode() if isinstance(value,(dict,list)) else value
        self.send_response(code)
        for k,v in {'Content-Type':ctype,'Content-Length':str(len(data)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
            'Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob: data:; font-src 'self' blob: data:; frame-src 'self'; frame-ancestors "+("'self'" if ctype=='application/pdf' else "'none'")+"; form-action 'self'; base-uri 'none'"}.items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def host_ok(self): return self.headers.get('Host') in ('127.0.0.1:8877','localhost:8877')
    def do_GET(self):
        if self.path=='/health': return self.reply(200,{'ok':True})
        if not self.host_ok(): return self.reply(403,{'error':'Acceso permitido únicamente por el túnel local.'})
        if self.path=='/api/app':
            try:return self.reply(200,app_data())
            except RecipientError as e:return self.reply(409,{'error':str(e)})
        if self.path.startswith('/api/document?'):
            query=parse_qs(urlparse(self.path).query)
            try:return self.reply(200,bundle_file(query.get('id',[''])[0],query.get('original',[None])[0]).read_bytes(),'application/pdf')
            except (OSError,ValueError):return self.reply(404,{'error':'Documento no disponible.'})
        if self.path.startswith('/api/case?'):
            try:return self.reply(200,case_documents(parse_qs(urlparse(self.path).query).get('id',[''])[0]))
            except RecipientError:return self.reply(404,{'error':'Expediente no encontrado.'})
        if self.path=='/api/state':
            cfg=settings(); st=read(DATA/'status.json')
            with db() as c: uncertain=c.execute("SELECT COUNT(*) FROM deliveries WHERE status IN ('sending','unknown')").fetchone()[0]
            return self.reply(200,{'settings':cfg,'status':st,'hasCredentials':(SECRETS/'pjf.json').exists(),'busy':LOCK.locked(),'preview':os.environ.get('EL_FEDERAL_PREVIEW')=='1',
                'csrf':CSRF,'uncertainDeliveries':uncertain,'telegramLinked':bool(read(TELEGRAM/'state.json').get('owner'))})
        if self.path.startswith('/pdfjs/'):
            file=(WEB/self.path.lstrip('/')).resolve()
            if not file.is_relative_to((WEB/'pdfjs').resolve()) or not file.is_file():return self.reply(404,{'error':'No encontrado'})
            ctype={'.mjs':'text/javascript; charset=utf-8','.js':'text/javascript; charset=utf-8','.wasm':'application/wasm','.ttf':'font/ttf','.otf':'font/otf'}.get(file.suffix,'application/octet-stream')
            return self.reply(200,file.read_bytes(),ctype)
        files={'/':'index.html','/app.js':'app.js','/style.css':'style.css','/logo.jpeg':'logo.jpeg','/pdf-viewer.js':'pdf-viewer.js'}
        if self.path in files:
            file=WEB/files[self.path]; ctype={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.jpeg':'image/jpeg'}[file.suffix]
            return self.reply(200,file.read_bytes(),ctype)
        return self.reply(404,{'error':'No encontrado'})
    def do_POST(self):
        if os.environ.get('EL_FEDERAL_PREVIEW')=='1': return self.reply(403,{'error':'Vista local de prueba: no admite credenciales ni conecta al portal.'})
        origin=self.headers.get('Origin')
        if not self.host_ok() or origin not in ('http://127.0.0.1:8877','http://localhost:8877') or self.headers.get('X-CSRF-Token')!=CSRF:
            return self.reply(403,{'error':'Abre el panel mediante el túnel local.'})
        if self.headers.get('Content-Type')!='application/json': return self.reply(415,{'error':'Formato no permitido.'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<10000: raise ValueError()
            value=json.loads(self.rfile.read(length))
            if self.path=='/api/case':
                save_case_label(value.get('id'),value.get('client',''),value.get('title',''))
                return self.reply(200,{'ok':True})
            if self.path=='/api/contacts':
                identity=directory().create(value.get('name',''),value.get('phone',''))
                return self.reply(201,{'id':identity})
            if self.path=='/api/contact-edit':
                directory().edit(value.get('id'),value.get('name',''),value.get('phone',''))
                return self.reply(200,{'ok':True})
            if self.path=='/api/audience':
                audience=directory().save(allowed_scope(value.get('scope')),value.get('inherit'),value.get('ids'),value.get('version'))
                return self.reply(200,audience)
            if self.path=='/api/invite':return self.reply(200,directory().invite(value.get('id')))
            if self.path=='/api/unlink':
                directory().revoke(value.get('id'));return self.reply(200,{'ok':True})
            if self.path=='/api/credentials':
                if not LOCK.acquire(blocking=False): return self.reply(409,{'error':'Hay una revisión en curso.'})
                try:
                    username=str(value.get('username','')).strip(); password=str(value.get('password',''))
                    if not username or not password or len(username)>200 or len(password)>500: raise ValueError()
                    write(SECRETS/'pjf.json',{'username':username,'password':password})
                    cfg=settings(); cfg.update(enabled=False,verified=False); write(DATA/'settings.json',cfg)
                    status(message='Acceso guardado. Pulsa Probar conexión.',lastComplete=None,pdfVerified=False)
                finally: LOCK.release()
                return self.reply(200,{'ok':True})
            if self.path in ('/api/verify','/api/review','/api/catalog'):
                mode=self.path.rsplit('/',1)[-1]
                if not start_job(mode): return self.reply(409,{'error':'Ya hay una revisión en curso.'})
                return self.reply(202,{'ok':True})
            if self.path=='/api/schedule':
                if LOCK.locked(): return self.reply(409,{'error':'Espera a que termine la revisión en curso.'})
                cfg=settings(); enabled=value.get('enabled')
                if not isinstance(enabled,bool): raise ValueError()
                if enabled and (not cfg['verified'] or not read(DATA/'status.json').get('lastComplete')):
                    return self.reply(409,{'error':'Completa primero la conexión y una revisión real.'})
                cfg['enabled']=enabled; write(DATA/'settings.json',cfg); status()
                return self.reply(200,{'ok':True})
            return self.reply(404,{'error':'No encontrado'})
        except RecipientError as e:return self.reply(409,{'error':str(e)})
        except Exception: return self.reply(400,{'error':'No se guardaron los datos. Revisa los campos e inténtalo de nuevo.'})

def main():
    os.umask(0o077)
    DATA.mkdir(parents=True,exist_ok=True); SECRETS.mkdir(parents=True,exist_ok=True)
    if not (DATA/'settings.json').exists(): write(DATA/'settings.json',settings())
    with db() as c: c.execute("UPDATE deliveries SET status='unknown' WHERE status='sending'")
    directory()
    # Recover the real case/document index from existing packages on first upgrade.
    for manifest_path in (DATA/'documents').glob('*/*/*/manifest.json'):
        try:
            m=read(manifest_path);file=manifest_path.parent/(m['fingerprint'][:24]+'.pdf')
            with db() as c:known=c.execute('SELECT 1 FROM bundles WHERE id=?',(m['id'],)).fetchone()
            if not known and file.is_file():
                catalog({'number':m['number'],'court':m['court']},'por verificar',m['caseId'])
                index_bundle(m,m,file,sum(x['pages'] for x in m['originals']),m['fingerprint'],[])
        except (ValueError,KeyError):pass
    status(busy=False)
    threading.Thread(target=scheduler,daemon=True).start()
    threading.Thread(target=recipient_worker,daemon=True).start()
    ThreadingHTTPServer((os.environ.get('EL_FEDERAL_BIND','0.0.0.0'),int(os.environ.get('EL_FEDERAL_PORT','8080'))),Handler).serve_forever()

if __name__=='__main__': main()
