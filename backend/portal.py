"""Read-only portal adapter. All entry points were observed in the PJF UI.

Never opens Notificaciones Electrónicas or accepts a personal notification.
Unexpected pages fail closed. Credentials and browser traces are never logged.
"""
import re
from urllib.parse import urljoin, urlparse
from core import BASE, ReviewError, iso_date, group_rows

LOGIN = BASE + '/juicioenlinea/Home/Login'
ROW_JS = '''el => ({text:el.innerText,cells:Array.from(el.children).map(c=>c.innerText.trim()),
 links:Array.from(el.querySelectorAll('a')).map(a=>({href:a.getAttribute('href'),text:a.innerText}))})'''

class Portal:
    def __init__(self, credentials, profile):
        if profile not in ('fisica','privada'): raise ReviewError('Perfil no autorizado.')
        self.credentials = credentials
        self.profile = profile
    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(headless=True)
        self.context = self.browser.new_context(viewport={'width':960,'height':900}, locale='es-MX', accept_downloads=True)
        self.page = self.context.new_page()
        self.page.set_default_timeout(25000)
        self.page.on('dialog', lambda dialog: dialog.dismiss())
        # A second layer prevents any accidentally introduced acknowledgement endpoint.
        def guard(route):
            path = urlparse(route.request.url).path.lower()
            if re.search(r'/(notificar|aceptarnotificacion|firmarnotificacion)(/|$)', path):
                route.abort()
            else: route.continue_()
        self.context.route('**/*', guard)
        try:
            self.page.goto(LOGIN, wait_until='domcontentloaded', timeout=45000)
            self.page.locator('#UserName').fill(self.credentials['username'])
            self.page.locator('#UserPassword').fill(self.credentials['password'])
            self.page.locator('#btnIngresaLogin').click()
            self.page.locator('#form0').wait_for(state='visible', timeout=30000)
            self.page.locator('#form0' if self.profile=='fisica' else '#form2').get_by_role('button').click()
            self.page.locator('#form0').wait_for(state='hidden',timeout=30000)
            self.page.locator('#btnConsultaExpedienteLista').wait_for(state='visible', timeout=30000)
            return self
        except Exception:
            self.__exit__(None,None,None)
            raise ReviewError('No se pudo iniciar sesión. Revisa tus datos o cualquier verificación que solicite el portal.') from None
    def __exit__(self,*_):
        try: self.browser.close()
        finally: self.pw.stop()
    def menu(self,label,heading):
        self.page.locator('#btnConsultaExpedienteLista').click()
        self.page.get_by_role('link',name=label,exact=True).click()
        self.page.get_by_role('heading',name=heading,exact=True).wait_for(state='visible')
        self.page.get_by_role('combobox',name='Mostrar entradas').select_option(label='100')
    def page_rows(self, selector):
        """Yield every rendered page; do not assume that 100 is the total."""
        table = self.page.locator(selector)
        seen = set()
        while True:
            rows = table.locator('tbody > tr:not(.child)')
            signature = tuple(rows.all_inner_texts())
            if signature in seen: raise ReviewError('La paginación del portal no avanzó.')
            seen.add(signature)
            for i in range(rows.count()):
                row = rows.nth(i)
                if 'No existen datos disponibles' in row.inner_text() or 'Ningún dato disponible' in row.inner_text():
                    continue
                yield row
            next_link = self.page.get_by_role('link',name='Siguiente',exact=True)
            if not next_link.count(): break
            disabled = next_link.evaluate("e=>e.classList.contains('disabled')||e.parentElement.classList.contains('disabled')||e.getAttribute('aria-disabled')==='true'")
            if disabled: break
            next_link.click()
            # DataTables redraw is synchronous; next iteration detects stalled pages.
    def expand(self, row):
        child = row.locator('xpath=following-sibling::tr[1]')
        if not child.count() or 'child' not in (child.get_attribute('class') or ''):
            row.locator('td').first.click()
        child = row.locator('xpath=following-sibling::tr[1]')
        if not child.count() or 'child' not in (child.get_attribute('class') or ''):
            raise ReviewError('El portal cambió la forma de mostrar los documentos.')
        return child
    def pending(self):
        self.menu('Acuerdos pendientes de Notificación Electrónica','ACUERDOS PENDIENTES DE NOTIFICACIÓN ELECTRÓNICA')
        return [r.evaluate(ROW_JS)['cells'] for r in self.page_rows('#tableOficialia')]
    def inventory(self):
        self.menu('Vista Global','VISTA GLOBAL EXPEDIENTES ELECTRÓNICOS')
        result=[]
        for row in self.page_rows('#tableOficialia'):
            data=row.evaluate(ROW_JS)
            if len(data['cells'])<6:raise ReviewError('La vista global cambió de columnas.')
            links=data['links']
            detail=next((x['href'] for x in links if '/DetalleSecretaria/' in (x['href'] or '')),None)
            if not detail:
                links=self.expand(row).locator('a').evaluate_all("els=>els.map(e=>({href:e.getAttribute('href')}))")
                detail=next((x['href'] for x in links if '/DetalleSecretaria/' in (x['href'] or '')),None)
            if detail:
                result.append({'number':data['cells'][1].strip(),'court':data['cells'][4],
                    'type':data['cells'][5],'party':data['cells'][3],'detail':urljoin(BASE,detail)})
        return result
    def recent(self):
        self.menu('Acuerdos Recientes','ACUERDOS RECIENTES')
        result=[]
        for row in self.page_rows('#tableOficialia'):
            data=row.evaluate(ROW_JS)
            if len(data['cells']) < 6: raise ReviewError('Columnas de acuerdos recientes no reconocidas.')
            child=self.expand(row)
            links=child.locator('a').evaluate_all("els=>els.map(e=>({href:e.getAttribute('href'),title:e.getAttribute('title')}))")
            detail=next((x['href'] for x in links if '/DetalleSecretaria/' in (x['href'] or '')),None)
            if not detail: raise ReviewError('No se encontró el enlace de consulta del expediente.')
            result.append({'number':re.sub(r'^[+−-]\s*','',data['cells'][0]).strip(),
                'type':data['cells'][1], 'court':data['cells'][3], 'party':data['cells'][4], 'date':iso_date(data['cells'][5]),
                'detail':urljoin(BASE,detail)})
        return result
    def case(self, record):
        url=record['detail']; parsed=urlparse(url)
        if parsed.hostname != urlparse(BASE).hostname or '/OrganoJurisdiccional/DetalleSecretaria/' not in parsed.path:
            raise ReviewError('Ruta de expediente no permitida.')
        self.page.goto(url,wait_until='domcontentloaded',timeout=45000)
        table=self.page.locator('#ExpedientesAutorizadosResult2')
        table.wait_for(state='visible')
        body=self.page.locator('body').inner_text()
        if 'No tienes notificaciones electrónicas pendientes.' not in body:
            return {'blocked':True,'rows':[],'reason':'No se confirmó la ausencia de notificaciones pendientes. No se abrieron documentos.'}
        # The observed direct detail response renders all 11 columns and all rows.
        # It has no pagination or responsive child rows; keep this path distinct.
        headers=table.locator('thead th').all_text_contents()
        if len(headers)!=11 or headers[8].strip()!='Cuaderno' or headers[9].strip()!='Documento Acuerdo':
            raise ReviewError('La tabla de documentos cambió; no se descargaron archivos.')
        records=[]
        for row in table.locator('tbody > tr').all():
            data=row.evaluate(ROW_JS); cells=data['cells']
            if len(cells)!=11: raise ReviewError('Columnas del expediente no reconocidas.')
            if cells[8] not in ('Principal','Incidental'): raise ReviewError('No se pudo identificar el cuaderno.')
            agreement_links=row.locator('td').nth(9).locator('a').evaluate_all("els=>els.map(e=>e.getAttribute('href'))")
            agreement=next((h for h in agreement_links if h and 'tipoArchivo=1' in h),None)
            promotions=row.locator('td').nth(2).locator('a').evaluate_all("els=>els.map(e=>e.getAttribute('href'))")
            annexes=[]
            annex_links=[x for x in data['links'] if '/AnexosPromocion?' in (x['href'] or '')]
            if annex_links:
                for link in annex_links:
                    annex_url=urljoin(BASE,link['href'])
                    if urlparse(annex_url).hostname!=urlparse(BASE).hostname: raise ReviewError('Anexo fuera del portal.')
                    annex_page=self.context.new_page()
                    try:
                        annex_page.goto(annex_url,wait_until='domcontentloaded',timeout=30000)
                        annex_page.get_by_text('Nombre del anexo',exact=True).wait_for(state='visible')
                        annexes.extend(annex_page.get_by_role('table').locator('a').evaluate_all("els=>els.map(e=>e.getAttribute('href'))"))
                    finally: annex_page.close()
                if not annexes: raise ReviewError('El portal anunció anexos pero no mostró archivos.')
            records.append({'number':cells[0].strip(), 'presented':iso_date(cells[1]),
                'date':iso_date(cells[4]),'published':iso_date(cells[5]), 'book':cells[8],
                'agreement':agreement,'promotions':promotions,'annexes':annexes})
        case_id=urlparse(url).path.rsplit('/',1)[-1]
        return {'blocked':False,'groups':group_rows(case_id,records)}
    def download(self, url):
        from core import document_url
        target=document_url(url)
        response=self.context.request.get(target,timeout=60000,max_redirects=0)
        try:
            if response.status != 200: raise ReviewError('No se pudo descargar un documento completo.')
            data=response.body()
            if not data.startswith(b'%PDF-') or len(data)>45*1024*1024:
                raise ReviewError('Documento no PDF o demasiado grande para el envío integrado.')
            return data
        finally: response.dispose()
