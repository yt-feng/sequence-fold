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
