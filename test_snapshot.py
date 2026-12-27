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
