import io,json,pathlib,tempfile,unittest
from unittest.mock import patch
import service

class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=pathlib.Path.cwd()/'work');self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name)
        for name in ('DATA','TELEGRAM','SECRETS'):
            path=self.root/name;path.mkdir();p=patch.object(service,name,path);p.start();self.addCleanup(p.stop)
        service.write(service.TELEGRAM/'state.json',{'owner':'101','active':True})
        self.record={'number':'100/2026','court':'Juzgado de prueba','type':'Amparo','party':'Parte','detail':'https://test/case1'}
        service.catalog(self.record,'fisica','case1');service.catalog({**self.record,'number':'200/2026'},'privada','case2')
        self.folder=service.DATA/'documents/case1/Principal/group1';self.folder.mkdir(parents=True)
        self.original='promocion-001-abcdef012345.pdf';self.pdf=b'%PDF-original-completo'
        (self.folder/self.original).write_bytes(self.pdf);self.merged=self.folder/'merged.pdf';self.merged.write_bytes(b'%PDF-integrado')
        service.write(self.folder/'manifest.json',{'originals':[{'kind':'promocion','file':self.original,'pages':3,'from':1,'sha256':'secret-unused'}]})
        service.index_bundle({'id':'group1','caseId':'case1','book':'Principal','date':'01/12/2026','published':'02/12/2026','promotions':['one'],'annexes':[]},self.record,self.merged,4,'fingerprint',['fisica'])
    def request(self,path,method='GET',body=None,csrf=None):
        payload=json.dumps(body).encode() if body is not None else b''
        headers={'Host':'127.0.0.1:8877','Origin':'http://127.0.0.1:8877','Content-Type':'application/json','Content-Length':str(len(payload)),'X-CSRF-Token':service.CSRF if csrf is None else csrf}
        raw=(method+' '+path+' HTTP/1.0\r\n'+''.join(k+': '+v+'\r\n' for k,v in headers.items())+'\r\n').encode()+payload
        class Socket:
            output=b''
            def makefile(self,*_):return io.BytesIO(raw)
            def sendall(self,data):self.output+=data
        sock=Socket();service.Handler(sock,('127.0.0.1',123),object())
        header,data=sock.output.split(b'\r\n\r\n',1)
        return int(header.split()[1]),header.decode(),data
    def test_client_labels_survive_catalog_refresh_without_changing_audience(self):
        repo=service.directory();repo.save('case:case1',False,[],0)
        before=service.app_data()['general']
        service.save_case_label('case1','Cliente & asociados','Carpeta propia')
        service.catalog({**self.record,'party':'Parte actualizada'},'privada','case1')
        data=service.app_data();case=next(c for c in data['cases'] if c['id']=='case1')
        self.assertEqual((case['client'],case['title']),('Cliente & asociados','Carpeta propia'))
        self.assertEqual(case['profiles'],['fisica','privada']);self.assertEqual(case['audience']['effectiveIds'],[])
        self.assertEqual(data['general'],before)
    def test_document_detail_is_scoped_and_does_not_expose_paths_or_source_urls(self):
        first=service.case_documents('case1');self.assertEqual(len(first['bundles']),1)
        self.assertEqual(service.case_documents('case2')['bundles'],[])
        original=first['bundles'][0]['originals'][0];self.assertEqual(set(original),{'kind','file','pages','from'})
        self.assertNotIn(str(service.DATA),json.dumps(first))
        self.assertEqual(self.request('/api/case?id=missing')[0],404)
    def test_original_and_integrated_pdf_are_unchanged_and_embeddable_only_same_origin(self):
        status,headers,data=self.request('/api/document?id=group1&original='+self.original)
        self.assertEqual(status,200);self.assertEqual(data,self.pdf)
        self.assertIn("frame-ancestors 'self'",headers)
        self.assertEqual(self.request('/api/document?id=group1')[2],b'%PDF-integrado')
        self.assertIn("frame-ancestors 'none'",self.request('/api/app')[1])
    def test_document_allowlist_and_path_traversal(self):
        for original in ['../records.sqlite','../../secrets/pjf.json','acuerdo-001-abcdef012345.pdf','C:\\secret.pdf','']:
            with self.assertRaises(FileNotFoundError):service.bundle_file('group1',original)
        (self.folder/'acuerdo-001-abcdef012345.pdf').write_bytes(b'not-in-manifest')
        with self.assertRaises(FileNotFoundError):service.bundle_file('group1','acuerdo-001-abcdef012345.pdf')
        with service.db() as c:c.execute('UPDATE bundles SET path=? WHERE id=?',('../SECRETS/pjf.json','group1'))
        self.assertEqual(self.request('/api/document?id=group1')[0],404)
    def test_label_post_requires_csrf_and_existing_case_and_valid_text(self):
        body={'id':'case1','client':'Cliente','title':'Nombre'}
        self.assertEqual(self.request('/api/case','POST',body,csrf='wrong')[0],403)
        for change in [{'id':'missing'},{'client':['invalid']},{'client':'a'*161},{'title':'two\nlines'}]:
            self.assertEqual(self.request('/api/case','POST',{**body,**change})[0],409)
        self.assertEqual(self.request('/api/case','POST',body)[0],200)

    def test_viewer_assets_are_served_without_exposing_application_source(self):
        status,headers,data=self.request('/pdfjs/pdf.mjs')
        self.assertEqual(status,200);self.assertIn('text/javascript',headers)
        self.assertIn('Content-Length: '+str(len(data)),headers)
        self.assertEqual(self.request('/pdfjs/../../service.py')[0],404)
        self.assertEqual(self.request('/pdfjs/../app.js')[0],404)
        self.assertEqual(self.request('/pdfjs/wasm/openjpeg.wasm')[0],200)

if __name__=='__main__':unittest.main()
