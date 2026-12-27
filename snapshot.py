"""Paced HTTP snapshots. Public HTTP(S) resources only."""
from collections import defaultdict,deque
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from urllib.parse import urlsplit,urljoin
import os,time,socket,ipaddress,requests,json,re,hashlib,tempfile,zipfile,sys,datetime
from pathlib import Path
from urllib.robotparser import RobotFileParser
from functools import lru_cache
from threading import Lock
AGENT="SequenceFold/1.0 (public document indexing)"
@lru_cache(maxsize=10000)
def public_host(host):
 try:
  answers=socket.getaddrinfo(host,None,type=socket.SOCK_STREAM)
  return bool(answers) and all(ipaddress.ip_address(x[-1][0]).is_global for x in answers)
 except (OSError,ValueError):return False
def allowed(url):
 try:
  p=urlsplit(url)
  return p.scheme in ('https','http') and not p.username and not p.password and p.port in (None,80,443) and bool(p.hostname) and '\\' not in url and public_host(p.hostname)
 except ValueError:return False
def transport(key):
 o=urlsplit(key);return o.scheme+'://'+o.netloc
def origin(key):return (urlsplit(key).hostname or '').removeprefix('www.')
