import unittest
from snapshot import allowed, origin, transport
class TestTransport(unittest.TestCase):
 def test_origin(self):
  self.assertEqual(origin("https://www.example.org/docs"),"example.org")
  self.assertEqual(transport("https://example.org/a?b=2"),"https://example.org")
 def test_address_policy(self):
  for u in ('http://127.0.0.1/','http://[::1]/','http://user@192.168.0.1','ftp://example.org','file:///etc/hosts'):
   self.assertFalse(allowed(u))
from unittest.mock import patch
from snapshot import Client, collect, install
class TestFold(unittest.TestCase):
 @patch('snapshot.retrieve',return_value=('https://example.org/robots.txt',200,b'User-agent: *\nDisallow: /internal'))
 def test_policy(self,get):
  self.assertEqual(Client().fetch("https://example.org/internal/test")[1],403)
  self.assertEqual(get.call_count,1)
 def test_frontier_and_dedup(self):
  class Fake:
   def fetch(self,u):return u,200,b'x'
  def follow(task,url,status,body):return [{'url':url},{'url':url+'/a'}]
  result=collect([{'url':'https://example.com'}],follow,Fake(),budget=4)
  self.assertEqual((result['requested'],result['ok'],len(result['pending'])),(4,4,1))
 def test_wrong_package(self):
  with self.assertRaises(ValueError):install(b'', '0'*64, None)


class TestScheduling(unittest.TestCase):
 @patch('snapshot.retrieve',return_value=('https://example.org/robots.txt',200,b'User-agent: *\nCrawl-delay: 60'))
 def test_long_delay_respected_after_policy(self,get):
  c=Client()
  items=[dict(url='https://example.org/item')]
  result=collect(items,lambda *args:self.fail('resource is not due'),c,seconds=1)
  self.assertEqual(result,dict(requested=0,ok=0,pending=items))
  self.assertEqual(get.call_count,1)
  self.assertGreater(c.next['example.org'],0)

 def test_unrelated_origin_can_run(self):
  import time
  from snapshot import Deferred
  starts=[]
  class Fake:
   def fetch(self,u):
    starts.append(u)
    if u.endswith('/wait') and len(starts)==1:return Deferred(time.monotonic()+0.04)
    return u,200,b'ok'
  a='https://example.org/wait';b='https://example.net/first'
  result=collect([dict(url=a),dict(url=b)],lambda *args:[],Fake(),workers=1,budget=2,seconds=3)
  self.assertEqual(starts,[a,b,a])
  self.assertEqual(result,dict(requested=2,ok=2,pending=[]))

 def test_preserve_frontier(self):
  import time
  from snapshot import Deferred
  class Fake:
   def fetch(self,u):
    if u.endswith('/slow'):return Deferred(time.monotonic()+200)
    return u,200,b'ok'
  plan=[dict(url='https://example.org/slow'),dict(url='https://example.org/same'),dict(url='https://example.net/done')]
  result=collect(plan,lambda *args:[],Fake(),workers=1,budget=4,seconds=1)
  self.assertEqual(result,dict(requested=1,ok=1,pending=plan[:2]))

class TestDocumentLimits(unittest.TestCase):
 def test_bounds(self):
  from snapshot import response_limit
  self.assertEqual(response_limit(99),99)
  self.assertEqual(response_limit(100000000),12000000)
  for v in (None,True,-1,0,1.1,'1000'):
   self.assertEqual(response_limit(v),3000000)
 @patch('snapshot.retrieve',return_value=('https://example.org/doc',200,b'content'))
 def test_per_item_limits(self,get):
  client=Client(pace=0)
  base='https://example.org'
  items=[dict(url=base+'/large',max_bytes=7000000),dict(url=base+'/small')]
  result=collect(items,lambda *args:[],client)
  self.assertEqual(result['ok'],2)
  self.assertEqual([c.args[1] for c in get.call_args_list],[540000,7000000,3000000])
 @patch('snapshot.allowed',return_value=True)
 @patch('snapshot.requests.get')
 def test_decoded_bytes_are_bounded(self,get,allowed):
  from snapshot import retrieve
  response=get.return_value.__enter__.return_value
  response.is_redirect=False
  response.status_code=200
  response.headers={'content-type':'text/plain'}
  response.iter_content.return_value=[b'abc',b'def']
  u='https://example.org/item'
  self.assertEqual(retrieve(u,6),(u,200,b'abcdef'))
  self.assertEqual(retrieve(u,5),(u,413,b''))

 @patch('snapshot.allowed',return_value=True)
 @patch('snapshot.requests.get')
 def test_digest_only_stream(self,get,allowed):
  import hashlib
  from snapshot import retrieve
  response=get.return_value.__enter__.return_value
  response.is_redirect=False
  response.status_code=200
  response.headers={'content-type':'Application/PDF; version=1.7'}
  data=b'%PDF-1.7'
  response.iter_content.return_value=[data[:2],data[2:]]
  u='https://example.org/document'
  self.assertEqual(retrieve(u),(u,415,b''))
  self.assertEqual(retrieve(u,8,digest_only=True),(u,200,hashlib.sha256(data).hexdigest().encode()))
  self.assertEqual(retrieve(u,7,digest_only=True),(u,413,b''))
  for body in (b'',b'%',b'%PDF-',b'<html>'):
   response.iter_content.return_value=[body]
   self.assertEqual(retrieve(u,digest_only=True),(u,415,b''))
  response.headers={'content-type':'text/html'}
  response.iter_content.return_value=[data]
  self.assertEqual(retrieve(u,digest_only=True),(u,415,b''))

 @patch('snapshot.retrieve')
 def test_digest_option_and_policy(self,get):
  u='https://example.org'
  get.side_effect=[(u+'/robots.txt',200,b'User-agent: *\nDisallow: /internal'),
                   (u+'/a',200,b'0'*64),(u+'/b',200,b'text')]
  tasks=[dict(url=u+'/internal',digest_only=True),dict(url=u+'/a',digest_only=True),
         dict(url=u+'/b',digest_only='false',max_bytes=4)]
  results=[]
  collect(tasks,lambda t,url,status,body:results.append((status,body)),Client(pace=0))
  self.assertEqual(results,[(403,b''),(200,b'0'*64),(200,b'text')])
  self.assertEqual([call.kwargs.get('digest_only') for call in get.call_args_list],[None,True,False])
  self.assertEqual(get.call_args_list[0].args[1],540000)

class TestSelectedPages(unittest.TestCase):
 def document(self):
  from io import BytesIO
  from pypdf import PdfWriter
  from pypdf.generic import NameObject as N,DictionaryObject as D,DecodedStreamObject
  doc=PdfWriter()
  face=D({N('/Type'):N('/Font'),N('/Subtype'):N('/Type1'),N('/BaseFont'):N('/Helvetica')})
  for label in ['One','Two','Three']:
   page=doc.add_blank_page(600,600)
   page[N('/Resources')]=D({N('/Font'):D({N('/FontA'):face})})
   stream=DecodedStreamObject()
   stream.set_data(('BT /FontA 12 Tf 50 500 Td ('+label+') Tj ET').encode())
   page.replace_contents(stream)
  out=BytesIO()
  doc.write(out)
  return out.getvalue()
 def test_text_output(self):
  import hashlib,json
  from snapshot import page_text
  data=self.document()
  code,body=page_text(data,[3,1,1,5])
  self.assertEqual(code,200)
  expected=dict(count=3,pages=[[1,'One'],[3,'Three']],sha256=hashlib.sha256(data).hexdigest())
  self.assertEqual(json.loads(body),expected)
  self.assertEqual(page_text(b'broken',[1]),(415,b''))
  self.assertEqual(page_text(b'%PDF-broken',[1]),(422,b''))
 def test_invalid_input(self):
  from snapshot import selection,pdf_limit
  self.assertEqual(selection([512,1,3,3]),(1,3,512))
  for v in [None,False,[False],[0],['1'],[1.1],[-1],[513],list(range(1,42)),[],{},'123']:
   self.assertEqual(selection(v),())
  self.assertEqual(pdf_limit(None),3000000)
  self.assertEqual(pdf_limit(99999999),32000000)
 @patch('snapshot.allowed',return_value=True)
 @patch('snapshot.requests.get')
 def test_require_origin_and_mime(self,get,allowed):
  from snapshot import retrieve
  response=get.return_value.__enter__.return_value
  response.is_redirect=False
  response.status_code=200
  response.headers={'content-type':'application/pdf'}
  response.iter_content.return_value=[b'%P',b'DF-body']
  u='https://example.org/item'
  self.assertEqual(retrieve(u,6,pdf_pages=[1]),(u,413,b''))
  self.assertEqual(retrieve(u,10,pdf_pages=[1],digest_only=True),(u,415,b''))
  response.iter_content.return_value=[b'<body>']
  self.assertEqual(retrieve(u,20,pdf_pages=[1]),(u,415,b''))
  response.headers={'content-type':'text/html'}
  self.assertEqual(retrieve(u,20,pdf_pages=[1]),(u,415,b''))
  response.is_redirect=True
  self.assertEqual(retrieve(u,20,pdf_pages=[1]),(u,310,b''))
 @patch('snapshot.retrieve')
 def test_paced_page_jobs(self,get):
  u='https://example.org'
  get.side_effect=[(u+'/robots.txt',200,b'User-agent: *\nDisallow: /deny'),(u+'/d',200,b'json')]
  jobs=[dict(url=u+'/deny',pdf_pages=[1]),dict(url=u+'/a',pdf_pages=[]),
        dict(url=u+'/b',pdf_pages=[1],digest_only=True),dict(url=u+'/c',pdf_pages=None),
        dict(url=u+'/d',pdf_pages=[2],max_bytes=22000000)]
  got=[]
  collect(jobs,lambda task,url,status,body:got.append(status),Client(pace=0))
  self.assertEqual(got,[403,415,415,415,200])
  self.assertEqual(get.call_args.kwargs['pdf_pages'],[2])
  self.assertEqual(get.call_args.args[1],22000000)
