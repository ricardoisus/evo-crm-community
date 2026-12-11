#!/usr/bin/env python3
"""Troca só a imagem do serviço do processor (stack 05_evo_processor) pelo Portainer, com backup do compose.

Uso: deploy-processor-imagem.py <imagem@digest|imagem:tag> [--dry-run]
Rollback: rodar de novo com a imagem anterior (ver README). Sem segredos em argumentos ou saída.
"""
import json
import shlex
import subprocess
import sys
from datetime import datetime, timezone

args = [a for a in sys.argv[1:] if a != "--dry-run"]
if len(args) != 1:
    raise SystemExit(__doc__)
sys.path.insert(0, "/Users/ricardohenrique/Private")
from private_env import load_private_env

credential = load_private_env("credenciais/Vetorial/vetorial.env", keys=["VETORIAL_PORTAINER_CREDENTIAL"])["VETORIAL_PORTAINER_CREDENTIAL"]
remote = r'''
import json,sys,os,urllib.request,urllib.error,yaml
p=json.load(sys.stdin)
headers={'Content-Type':'application/json'}
def req(path,method='GET',body=None):
    r=urllib.request.Request('http://127.0.0.1:9000/api'+path,data=None if body is None else json.dumps(body).encode(),headers=headers,method=method)
    try:
        with urllib.request.urlopen(r,timeout=300) as x: return json.load(x)
    except urllib.error.HTTPError as e: raise SystemExit('Portainer HTTP '+str(e.code)) from None
c=p['credential']
if c.startswith('ptr_'): headers['X-API-Key']=c
else:
    u,pw=c.split(':',1) if ':' in c else ('admin',c)
    headers['Authorization']='Bearer '+req('/auth','POST',{'Username':u,'Password':pw})['jwt']
s=next((x for x in req('/stacks') if x['Name']=='05_evo_processor'),None)
if not s: raise SystemExit('stack 05_evo_processor not found')
raw=req('/stacks/'+str(s['Id'])+'/file')['StackFileContent']
content=yaml.safe_load(raw)
if len(content['services'])!=1: raise SystemExit('unexpected stack layout')
svc=next(iter(content['services'].values()))
print('current image:', svc['image'])
if p['dry_run']: raise SystemExit(0)
d='/root/evo_crm/backups/'+p['stamp']
os.makedirs(d,exist_ok=True)
open(d+'/05_evo_processor.compose.yml','w').write(raw)
svc['image']=p['image']
req('/stacks/'+str(s['Id'])+'?endpointId='+str(s['EndpointId']),'PUT',
    {'StackFileContent':yaml.safe_dump(content,sort_keys=False),'Env':s.get('Env',[]),'Prune':False,'PullImage':True})
print('updated 05_evo_processor ->', p['image'], '| backup', d)
'''
payload = {"credential": credential, "image": args[0], "dry_run": "--dry-run" in sys.argv,
           "stamp": "processor-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")}
command = 'pid=$(docker inspect -f "{{.State.Pid}}" $(docker ps -q --filter name=portainer_portainer)); nsenter -t "$pid" -n python3 -c ' + shlex.quote(remote)
raise SystemExit(subprocess.run(["ssh", "hetzner", command], input=json.dumps(payload), text=True).returncode)
