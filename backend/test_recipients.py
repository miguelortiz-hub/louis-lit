import io,json,pathlib,tempfile,unittest
from unittest.mock import patch
from recipients import Recipients,RecipientError,phone,digest
import service

class AudienceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=pathlib.Path.cwd()/'work');self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name);self.repo=Recipients(self.root/'recipients.sqlite');self.repo.bootstrap('101')
        self.a=self.repo.create('Ana','+52 33 1234 5678');self.b=self.repo.create('Beto','+52 33 1234 5679');self.c=self.repo.create('Caro','+52 33 1234 5680');self.eid=0
    def event(self,kind,chat='202',**kwargs):
        self.eid+=1;return self.repo.event({'id':str(self.eid),'chat':chat,'kind':kind,**kwargs},now=100)
    def begin(self,identity=None,chat='202'):
        invite=self.repo.invite(identity or self.a,now=99);code=invite['command'].split(' ',1)[1][2:]
        result=self.event('invite',chat,hash=digest(code),name='Test')
        return invite,result
    def link(self,identity=None,chat='202',number='523312345678'):
        self.begin(identity,chat);return self.event('contact',chat,phone=number,contactUser=chat)
    def test_general_default_and_owner_migration_preserved(self):
        self.assertEqual(self.repo.resolve('case:123'),['101'])
        self.repo.save('global',False,[],1);self.repo.bootstrap('101');self.assertEqual(self.repo.resolve('case:123'),[])
        with self.assertRaises(RecipientError):self.repo.bootstrap('999')
    def test_maximum_three_unique_known_contacts_on_every_list(self):
        for scope,version in [('global',1),('case:123',0)]:
            for ids in [['owner',self.a,self.b,self.c],[self.a,self.a],['unknown'],[{}]]:
                with self.assertRaises(RecipientError):self.repo.save(scope,False,ids,version)
            self.repo.save(scope,False,['owner',self.a,self.b],version)
    def test_inheritance_override_empty_and_version_conflict(self):
        self.link();self.repo.save('global',False,['owner',self.a],1)
        self.assertEqual(self.repo.resolve('case:1'),['101','202'])
        self.repo.save('case:1',False,[self.a],0)
        self.assertEqual(self.repo.resolve('case:1'),['202'])
        with self.assertRaises(RecipientError):self.repo.save('case:1',False,['owner'],0)
        self.repo.save('case:1',False,[],1);self.assertEqual(self.repo.resolve('case:1'),[])
        self.repo.save('case:1',True,[],2);self.assertEqual(self.repo.resolve('case:1'),['101','202'])
    def test_normalized_phone_duplicates_and_invalid_numbers(self):
        self.assertEqual(phone('+5213312345678'),phone('+52 33 1234 5678'))
        with self.assertRaises(RecipientError):self.repo.create('Duplicado','+5213312345678')
        for number in ['3312345678','+000000000','+52<script>','']:
            with self.assertRaises(RecipientError):phone(number)
    def test_invitation_only_binds_matching_own_phone(self):
        invite,result=self.begin();self.assertTrue(result['reply_markup']['keyboard'][0][0]['request_contact'])
        self.repo.save('case:1',False,[self.a],0);self.assertEqual(self.repo.resolve('case:1'),[])
        self.event('contact',phone='523312345678',contactUser='303');self.assertEqual(self.repo.resolve('case:1'),[])
        self.event('contact',phone='523312345679',contactUser='202');self.assertEqual(self.repo.resolve('case:1'),[])
        self.event('contact',phone='5213312345678',contactUser='202');self.assertEqual(self.repo.resolve('case:1'),['202'])
        code=invite['command'].split(' ',1)[1][2:]
        self.assertNotIn(code,(self.root/'recipients.sqlite').read_bytes().decode('latin1'))
        self.assertIn('utilizó',self.event('invite','303',hash=digest(code))['text'])
    def test_expired_replaced_and_revoked_invites_fail(self):
        first=self.repo.invite(self.a,now=99);second=self.repo.invite(self.a,now=99)
        self.assertIn('venció',self.event('invite',hash=digest(first['command'].split(' ',1)[1][2:]))['text'])
        expired=self.repo.event({'id':'90','chat':'202','kind':'invite','hash':digest(second['command'].split(' ',1)[1][2:])},now=86500)
        self.assertIn('venció',expired['text'])
        self.begin();self.repo.revoke(self.a);self.event('contact',phone='523312345678',contactUser='202')
        self.assertFalse(next(c for c in self.repo.contacts() if c['id']==self.a)['linked'])
    def test_pausing_and_revoking_do_not_fall_back_to_general(self):
        self.link();self.repo.save('case:1',False,[self.a],0)
        self.event('stop');self.assertEqual(self.repo.resolve('case:1'),[])
        self.event('resume');self.assertEqual(self.repo.resolve('case:1'),['202'])
        self.repo.revoke(self.a);self.assertEqual(self.repo.resolve('case:1'),[])
        self.assertEqual(self.repo.resolve('case:other',False),[])
    def test_editing_phone_invalidates_invite_and_cannot_change_linked_phone(self):
        self.begin();self.repo.edit(self.a,'Ana','+523312345681')
        self.event('contact',phone='523312345678',contactUser='202')
        self.assertFalse(next(c for c in self.repo.contacts() if c['id']==self.a)['linked'])
        self.link(number='523312345681')
        with self.assertRaises(RecipientError):self.repo.edit(self.a,'Ana','+523312345682')
        self.repo.edit(self.a,'Ana actualizada','+523312345681')
    def test_repeated_event_cannot_bind_twice_and_admin_not_rebound(self):
        invite,result=self.begin(chat='101');self.assertIn('ya está vinculada',result['text'])
        event={'id':'999','chat':'202','kind':'status'}
        self.assertIsNotNone(self.repo.event(event));self.assertIsNone(self.repo.event(event))
        self.assertNotIn('chat',self.repo.contacts()[0])
    def test_dispatch_restricts_case_and_deduplicates_per_chat(self):
        self.link();self.link(self.b,'303','523312345679')
        telegram_folder=self.root/'telegram';telegram_folder.mkdir();service.write(telegram_folder/'state.json',{'owner':'101','active':True})
        self.repo.save('global',False,['owner',self.a],1);self.repo.save('case:special',False,[self.a,self.b],0)
        with patch.object(service,'DATA',self.root),patch.object(service,'TELEGRAM',telegram_folder),patch.object(service,'telegram') as send:
            self.assertEqual(service.deliver_case('doc','caption','special',b'pdf'),(2,0))
            self.assertEqual([call.args[1]['chat_id'] for call in send.call_args_list],['202','303'])
            self.assertEqual(service.deliver_case('doc','caption','special',b'pdf'),(0,0))
            self.assertEqual(send.call_count,2)
    def test_one_recipient_failure_does_not_stop_others(self):
        self.link();telegram_folder=self.root/'telegram';telegram_folder.mkdir();service.write(telegram_folder/'state.json',{'owner':'101','active':True})
        self.repo.save('global',False,['owner',self.a],1)
        with patch.object(service,'DATA',self.root),patch.object(service,'TELEGRAM',telegram_folder),patch.object(service,'telegram',side_effect=[service.ReviewError('failed'),None]) as send:
            self.assertEqual(service.deliver_case('doc','caption','case'),(1,1));self.assertEqual(send.call_count,2)
    def test_http_mutations_require_csrf_origin_and_registered_case(self):
        telegram_folder=self.root/'telegram';telegram_folder.mkdir();service.write(telegram_folder/'state.json',{'owner':'101','active':True})
        with patch.object(service,'DATA',self.root),patch.object(service,'TELEGRAM',telegram_folder):
            def request(body,csrf=service.CSRF):
                data=json.dumps(body).encode()
                raw=(f'POST /api/audience HTTP/1.0\r\nHost: 127.0.0.1:8877\r\nOrigin: http://127.0.0.1:8877\r\nContent-Type: application/json\r\nX-CSRF-Token: {csrf}\r\nContent-Length: {len(data)}\r\n\r\n').encode()+data
                class Socket:
                    output=b''
                    def makefile(self,*_):return io.BytesIO(raw)
                    def sendall(self,data):self.output+=data
                socket=Socket();service.Handler(socket,('127.0.0.1',12345),object())
                header,payload=socket.output.split(b'\r\n\r\n',1)
                return int(header.split()[1]),json.loads(payload)
            body={'scope':'global','inherit':False,'ids':['owner',self.a],'version':1}
            self.assertEqual(request(body,'wrong')[0],403)
            self.assertEqual(request({**body,'scope':'case:missing','version':0})[0],409)
            self.assertEqual(request(body)[0],200);self.assertEqual(request(body)[0],409)

if __name__=='__main__':unittest.main()
