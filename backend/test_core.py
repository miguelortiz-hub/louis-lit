import io, pathlib, tempfile, unittest
from datetime import datetime,timezone
from unittest.mock import patch
from core import due_slot,group_rows,document_url,ReviewError,PROFILES
import service

def url(name='a.pdf',kind=1):
    return f'https://serviciosenlinea.pjf.gob.mx/juicioenlinea/juicioenlinea/OrganoJurisdiccional/DescargarAcuse2?idOrgano=5745&tipoArchivo={kind}&nombreArchivo={name}'
def row(promo,book='Principal'):
    return {'number':'1','book':book,'date':'2026-12-09','published':'2026-12-10','agreement':url(), 'promotions':[url(promo,3)],'annexes':[]}

class Rules(unittest.TestCase):
    def test_schedule_mexico_not_server_timezone(self):
        self.assertIsNone(due_slot(datetime(2026,12,11,15,19,tzinfo=timezone.utc),[]))
        self.assertEqual(due_slot(datetime(2026,12,11,15,20,tzinfo=timezone.utc),[]),'2026-12-11T09:20')
        self.assertEqual(due_slot(datetime(2026,12,12,1,0,tzinfo=timezone.utc),[]),'2026-12-11T19:00')
    def test_no_duplicate_slots_or_historical_flood(self):
        t=datetime(2026,12,12,2,0,tzinfo=timezone.utc)
        self.assertEqual(due_slot(t,[]),'2026-12-11T19:00')
        self.assertIsNone(due_slot(t,['2026-12-11T19:00']))
    def test_exactly_requested_profiles(self): self.assertEqual(set(PROFILES),{'fisica','privada'})
    def test_shared_agreement_keeps_every_promotion(self):
        grouped=group_rows('case',[row('one.pdf'),row('two.pdf'),row('one.pdf')])
        self.assertEqual(len(grouped),1);self.assertEqual(len(grouped[0]['promotions']),2)
        self.assertEqual(len(grouped[0]['rows']),3)
    def test_books_and_case_ids_never_mixed(self):
        self.assertEqual(len(group_rows('case',[row('one.pdf'),row('one.pdf','Incidental')])),2)
        self.assertNotEqual(group_rows('one',[row('one.pdf')])[0]['id'],group_rows('two',[row('one.pdf')])[0]['id'])
    def test_personal_actions_and_external_urls_rejected(self):
        for link in [url().replace('DescargarAcuse2','Notificar'),url().replace('serviciosenlinea.pjf.gob.mx','evil.test'),url().replace('tipoArchivo=1','tipoArchivo=7'),url()+'#x']:
            with self.assertRaises(ReviewError): document_url(link)
    def test_unknown_book_or_missing_agreement_blocks_bundle(self):
        with self.assertRaises(ReviewError): group_rows('a',[row('one.pdf','Desconocido')])
        r=row('one.pdf');r['agreement']=None
        with self.assertRaises(ReviewError): group_rows('a',[r])

class Delivery(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=pathlib.Path.cwd()/'work');self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name)
        self.p=patch.object(service,'DATA',self.root);self.p.start();self.addCleanup(self.p.stop)
    def test_uncertain_send_never_repeated(self):
        with patch.object(service,'recipient',return_value='123'),patch.object(service,'telegram',side_effect=ReviewError('failure')) as send:
            with self.assertRaises(ReviewError):service.deliver_once('id','text')
            self.assertFalse(service.deliver_once('id','text'));self.assertEqual(send.call_count,1)
        with service.db() as c:self.assertEqual(c.execute('SELECT status FROM deliveries').fetchone()[0],'unknown')
    def test_confirmed_delivery_deduplicates(self):
        with patch.object(service,'recipient',return_value='123'),patch.object(service,'telegram') as send:
            self.assertTrue(service.deliver_once('id','text'));self.assertFalse(service.deliver_once('id','text'))
            self.assertEqual(send.call_count,1)
    def test_originals_and_all_pages_preserved(self):
        from pypdf import PdfReader,PdfWriter
        def pdf(pages):
            writer=PdfWriter()
            for _ in range(pages):writer.add_blank_page(width=612,height=792)
            out=io.BytesIO();writer.write(out);return out.getvalue()
        docs={url('one.pdf',3):pdf(2),url('annex.pdf',3):pdf(3),url():pdf(4)}
        class Portal:
            def download(self,u):return docs[u]
        r=row('one.pdf');r['annexes']=[url('annex.pdf',3)]
        g=group_rows('case',[r])[0]
        fingerprint,file,pages=service.package(Portal(),g,{'number':'1/2026','court':'Prueba'})
        self.assertEqual(pages,9);self.assertEqual(len(PdfReader(file).pages),9)
        manifest=service.read(file.parent/'manifest.json')
        for original in manifest['originals']:
            self.assertIn((file.parent/original['file']).read_bytes(),docs.values())

class Profiles(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=pathlib.Path.cwd()/'work');self.addCleanup(self.temp.cleanup)
        root=pathlib.Path(self.temp.name)
        for name in ('DATA','SECRETS','TELEGRAM'):
            folder=root/name;folder.mkdir();p=patch.object(service,name,folder);p.start();self.addCleanup(p.stop)
        service.write(service.SECRETS/'pjf.json',{'username':'test-only','password':'test-only'})
        service.write(service.TELEGRAM/'state.json',{'owner':'123','active':True})
    def portal(self,fail_private=False):
        entered=[]
        class Fake:
            def __init__(self,credentials,profile):self.profile=profile
            def __enter__(self):
                entered.append(self.profile)
                if fail_private and self.profile=='privada':raise ReviewError('Perfil no disponible')
                return self
            def __exit__(self,*_):pass
            def pending(self):return []
            def inventory(self):return self.recent()
            def recent(self):return [{'number':'1/2026','court':'Prueba','date':'2026-12-09','detail':'https://example.test/one'}]
            def case(self,record):return {'blocked':False,'groups':group_rows('case',[row('one.pdf')])}
        return Fake,entered
    def test_verification_requires_both_profiles(self):
        fake,entered=self.portal()
        with patch.object(service,'Portal',fake):service.review('verify')
        self.assertEqual(entered,['fisica','privada']);self.assertTrue(service.settings()['verified'])
        self.assertFalse(service.settings()['enabled'])
    def test_failure_in_private_never_marks_review_complete(self):
        fake,entered=self.portal(True)
        file=service.DATA/'dummy.pdf';file.write_bytes(b'test')
        with patch.object(service,'Portal',fake),patch.object(service,'package',return_value=('same',file,1)),patch.object(service,'telegram') as send:
            with self.assertRaises(ReviewError):service.review('review')
            self.assertFalse(service.read(service.DATA/'status.json').get('lastComplete'))
            send.assert_not_called()
    def test_same_agreement_in_both_profiles_sent_only_once(self):
        fake,entered=self.portal();file=service.DATA/'dummy.pdf';file.write_bytes(b'test')
        with patch.object(service,'Portal',fake),patch.object(service,'package',return_value=('same',file,1)),patch.object(service,'telegram') as send:
            service.review('review');service.review('review')
            self.assertEqual(send.call_count,1)
        self.assertEqual(service.read(service.DATA/'status.json')['prepared'],1)

if __name__=='__main__':unittest.main()
