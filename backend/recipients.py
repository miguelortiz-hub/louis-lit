"""Recipient directory, three-slot audiences and phone-verified Telegram invitations."""
import hashlib, json, re, secrets, sqlite3, time, uuid
from contextlib import contextmanager

class RecipientError(ValueError): pass

def phone(value):
    cleaned=re.sub(r'[\s().-]','',str(value))
    if not re.fullmatch(r'\+[1-9]\d{7,14}',cleaned):
        raise RecipientError('Incluye el código de país, por ejemplo +52 y los diez dígitos.')
    # Telegram may return the old +521 mobile prefix for Mexican accounts.
    if cleaned.startswith('+521') and len(cleaned)==14: cleaned='+52'+cleaned[4:]
    return cleaned

def digest(value): return hashlib.sha256(value.encode()).hexdigest()

class Recipients:
    def __init__(self,path):
        self.path=path
        with self.connect() as c:
            c.executescript('''
              CREATE TABLE IF NOT EXISTS contacts (
                id TEXT PRIMARY KEY,name TEXT NOT NULL,phone TEXT UNIQUE,chat TEXT UNIQUE,
                owner INTEGER NOT NULL DEFAULT 0,paused INTEGER NOT NULL DEFAULT 0,
                telegram_name TEXT,linked_at REAL);
              CREATE TABLE IF NOT EXISTS audiences (
                scope TEXT PRIMARY KEY,inherit INTEGER NOT NULL,ids TEXT NOT NULL,version INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS invitations (
                hash TEXT PRIMARY KEY,contact TEXT NOT NULL,expires REAL NOT NULL,used INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS link_sessions (
                chat TEXT PRIMARY KEY,invite TEXT NOT NULL,telegram_name TEXT);
              CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY);
            ''')
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path,timeout=15);c.row_factory=sqlite3.Row
        try:
            c.execute('BEGIN IMMEDIATE');yield c;c.commit()
        except Exception:c.rollback();raise
        finally:c.close()
    def bootstrap(self,owner):
        if not owner or not str(owner).isdigit():raise RecipientError('Falta la cuenta administradora vinculada.')
        with self.connect() as c:
            old=c.execute('SELECT * FROM contacts WHERE owner=1').fetchone()
            if old and old['chat']!=str(owner):raise RecipientError('La cuenta administradora cambió; revisa las vinculaciones.')
            if not old:
                c.execute('INSERT INTO contacts(id,name,chat,owner,linked_at) VALUES (?,?,?,?,?)',
                    ('owner','Tu cuenta administradora',str(owner),1,time.time()))
            c.execute('INSERT OR IGNORE INTO audiences VALUES (?,?,?,?)',('global',0,json.dumps(['owner']),1))
    def contacts(self,owner_active=True):
        with self.connect() as c: rows=c.execute('SELECT * FROM contacts ORDER BY owner DESC,name').fetchall()
        return [{'id':r['id'],'name':r['name'],'phone':r['phone'] or '', 'owner':bool(r['owner']),
            'linked':bool(r['chat']),'paused':(not owner_active if r['owner'] else bool(r['paused'])),
            'telegramName':r['telegram_name'] or ('Cuenta administradora' if r['owner'] else ''),
            'linkedAt':r['linked_at']} for r in rows]
    def create(self,name,number):
        name=str(name).strip();number=phone(number)
        if not 1<=len(name)<=100:raise RecipientError('Escribe un nombre de hasta 100 caracteres.')
        identity=uuid.uuid4().hex
        try:
            with self.connect() as c:c.execute('INSERT INTO contacts(id,name,phone) VALUES (?,?,?)',(identity,name,number))
        except sqlite3.IntegrityError:raise RecipientError('Ese teléfono ya está registrado. Selecciónalo en los contactos existentes.') from None
        return identity
    def audience(self,scope):
        with self.connect() as c:
            row=c.execute('SELECT * FROM audiences WHERE scope=?',(scope,)).fetchone()
            general=c.execute('SELECT * FROM audiences WHERE scope=?',('global',)).fetchone()
        inherited=bool(row['inherit']) if row else scope!='global'
        own=json.loads(row['ids']) if row else []
        return {'scope':scope,'inherit':inherited,'ids':own,'version':row['version'] if row else 0,
            'effectiveIds':json.loads(general['ids']) if inherited and general else own}
    def save(self,scope,inherit,ids,version):
        if not isinstance(inherit,bool) or not isinstance(ids,list) or any(not isinstance(x,str) for x in ids) or len(ids)>3 or len(set(ids))!=len(ids):
            raise RecipientError('Elige como máximo tres destinatarios distintos.')
        if scope=='global' and inherit:raise RecipientError('La lista general no puede heredar otra lista.')
        if any(not isinstance(x,str) for x in ids):raise RecipientError('Destinatarios inválidos.')
        with self.connect() as c:
            old=c.execute('SELECT version FROM audiences WHERE scope=?',(scope,)).fetchone()
            if version!=(old['version'] if old else 0):raise RecipientError('La lista cambió en otra ventana. Recarga antes de guardar.')
            for identity in ids:
                if not c.execute('SELECT 1 FROM contacts WHERE id=?',(identity,)).fetchone():raise RecipientError('Uno de los destinatarios ya no existe.')
            c.execute('INSERT OR REPLACE INTO audiences VALUES (?,?,?,?)',(scope,int(inherit),json.dumps([] if inherit else ids),version+1))
        return self.audience(scope)
    def edit(self,identity,name,number):
        name=str(name).strip();number=phone(number)
        if not 1<=len(name)<=100:raise RecipientError('Escribe un nombre de hasta 100 caracteres.')
        try:
            with self.connect() as c:
                row=c.execute('SELECT * FROM contacts WHERE id=?',(identity,)).fetchone()
                if not row or row['owner']:raise RecipientError('No se puede editar esta cuenta.')
                if row['chat'] and row['phone']!=number:raise RecipientError('Desvincula la cuenta antes de cambiar su teléfono.')
                if row['phone']!=number:c.execute('UPDATE invitations SET used=1 WHERE contact=?',(identity,))
                c.execute('UPDATE contacts SET name=?,phone=? WHERE id=?',(name,number,identity))
        except sqlite3.IntegrityError:raise RecipientError('Ese teléfono ya está registrado.') from None
    def resolve(self,scope,owner_active=True):
        audience=self.audience(scope);result=[]
        with self.connect() as c:
            for identity in audience['effectiveIds']:
                row=c.execute('SELECT * FROM contacts WHERE id=?',(identity,)).fetchone()
                if row and row['chat'] and not row['paused'] and (not row['owner'] or owner_active):
                    if row['chat'] not in result:result.append(row['chat'])
        return result
    def invite(self,identity,now=None):
        now=time.time() if now is None else now;code=secrets.token_urlsafe(24)
        with self.connect() as c:
            row=c.execute('SELECT * FROM contacts WHERE id=?',(identity,)).fetchone()
            if not row or row['owner'] or row['chat']:raise RecipientError('El destinatario ya está vinculado o no admite una invitación.')
            c.execute('UPDATE invitations SET used=1 WHERE contact=?',(identity,))
            c.execute('INSERT INTO invitations VALUES (?,?,?,0)',(digest(code),identity,now+86400))
        return {'url':'https://t.me/Elfederalbot?start=r_'+code,'command':'/start r_'+code,'expiresAt':now+86400}
    def revoke(self,identity):
        with self.connect() as c:
            row=c.execute('SELECT * FROM contacts WHERE id=?',(identity,)).fetchone()
            if not row or row['owner']:raise RecipientError('La cuenta administradora no se desvincula desde esta lista.')
            c.execute('UPDATE contacts SET chat=NULL,telegram_name=NULL,linked_at=NULL,paused=0 WHERE id=?',(identity,))
            c.execute('UPDATE invitations SET used=1 WHERE contact=?',(identity,))
    def event(self,event,now=None):
        """Minimal events from the sole bot consumer. No raw Telegram message is persisted."""
        now=time.time() if now is None else now
        chat=str(event.get('chat',''));eid=str(event.get('id',''));kind=event.get('kind')
        if not re.fullmatch(r'\d{1,20}',chat) or not re.fullmatch(r'\d{1,20}',eid):raise RecipientError('Evento inválido.')
        name=str(event.get('name',''))[:100]
        remove={'remove_keyboard':True}
        def reply(text,keyboard=None):return {'chat':chat,'text':text,'reply_markup':keyboard or remove}
        with self.connect() as c:
            if c.execute('SELECT 1 FROM events WHERE id=?',(eid,)).fetchone():return None
            c.execute('INSERT INTO events VALUES (?)',(eid,))
            if kind=='invite':
                invite=c.execute('SELECT i.*,r.chat AS linked FROM invitations i JOIN contacts r ON r.id=i.contact WHERE i.hash=?',(event.get('hash'),)).fetchone()
                if not invite or invite['used'] or invite['expires']<=now or invite['linked']:
                    return reply('Esta invitación venció o ya se utilizó. Pide al administrador un enlace nuevo.')
                if c.execute('SELECT 1 FROM contacts WHERE chat=?',(chat,)).fetchone():
                    return reply('Esta cuenta de Telegram ya está vinculada. El administrador puede elegirla en otras listas sin volver a vincularla.')
                c.execute('INSERT OR REPLACE INTO link_sessions VALUES (?,?,?)',(chat,event['hash'],name))
                return reply('Para vincularte con Louis Lit, confirma tu propio número usando el botón de abajo. Debe coincidir con el registrado por el administrador.',
                    {'keyboard':[[{'text':'Compartir mi número','request_contact':True}]],'resize_keyboard':True,'one_time_keyboard':True})
            if kind=='contact':
                session=c.execute('SELECT * FROM link_sessions WHERE chat=?',(chat,)).fetchone()
                if not session:return reply('Abre primero tu enlace de invitación de Louis Lit.')
                invite=c.execute('SELECT * FROM invitations WHERE hash=?',(session['invite'],)).fetchone()
                if not invite or invite['used'] or invite['expires']<=now:return reply('La invitación venció o fue reemplazada. Solicita un enlace nuevo.')
                record=c.execute('SELECT * FROM contacts WHERE id=?',(invite['contact'],)).fetchone()
                try:shared=phone('+'+str(event.get('phone','')).lstrip('+'))
                except RecipientError:shared=None
                if str(event.get('contactUser'))!=chat or not record or record['phone']!=shared:
                    return reply('El contacto enviado no coincide con tu cuenta y el número registrado. Usa el botón para compartir tu propio número o pide al administrador que revise el registro.')
                if record['chat'] or c.execute('SELECT 1 FROM contacts WHERE chat=?',(chat,)).fetchone():
                    return reply('Esta cuenta o invitación ya está vinculada. Pide al administrador revisar el registro.')
                c.execute('UPDATE contacts SET chat=?,telegram_name=?,linked_at=?,paused=0 WHERE id=?',(chat,session['telegram_name'],now,record['id']))
                c.execute('UPDATE invitations SET used=1 WHERE contact=?',(record['id'],))
                c.execute('DELETE FROM link_sessions WHERE chat=?',(chat,))
                return reply('Tu cuenta quedó vinculada a Louis Lit. Recibirás las novedades de los expedientes que el administrador te asigne.\n/estado — ver tu vinculación\n/stop — pausar tus avisos\n/reanudar — volver a recibirlos')
            record=c.execute('SELECT * FROM contacts WHERE chat=?',(chat,)).fetchone()
            if not record:return reply('Para recibir avisos de Louis Lit necesitas una invitación del administrador.')
            if record['owner']:return None
            if kind=='stop':c.execute('UPDATE contacts SET paused=1 WHERE id=?',(record['id'],));return reply('Tus avisos quedaron pausados. Usa /reanudar para recibirlos de nuevo.')
            if kind=='resume':c.execute('UPDATE contacts SET paused=0 WHERE id=?',(record['id'],));return reply('Tus avisos están habilitados para los expedientes que tienes asignados.')
            return reply('Louis Lit\nTu cuenta: vinculada.\nRecepción: '+('pausada' if record['paused'] else 'habilitada')+'.\nEl administrador gestiona tus expedientes. No tienes acceso a sus credenciales ni a las funciones de administración.')
