import unittest
from snapshot import allowed, origin, transport
class TestTransport(unittest.TestCase):
 def test_origin(self):
  self.assertEqual(origin("https://www.example.org/docs"),"example.org")
  self.assertEqual(transport("https://example.org/a?b=2"),"https://example.org")
 def test_address_policy(self):
  for u in ('http://127.0.0.1/','http://[::1]/','http://user@192.168.0.1','ftp://example.org','file:///etc/hosts'):
   self.assertFalse(allowed(u))
