#!/usr/bin/env python3
"""Troca só a imagem do serviço 05_evo_processor (stack Portainer) pela imagem dada.

Uso:  deploy-processor-imagem.py <imagem@sha256:...> <pasta-de-backup>
  - <pasta-de-backup>: nome sob manager01:/root/evo_crm/backups/ (ex.: processor-20261209-transcricao);
    o compose anterior é gravado lá antes do PUT.
Credencial: Private/credenciais/Vetorial/vetorial.env -> VETORIAL_PORTAINER_CREDENTIAL (só em memória).
Portainer responde só pelo netns do container portainer_portainer (ssh hetzner + nsenter).
Rollback: rodar de novo com o digest anterior (impresso como "antes").
"""
import json
import re
import shlex
import subprocess
import sys

sys.path.insert(0, "/Users/ricardohenrique/Private")
from private_env import load_private_env  # noqa: E402

if len(sys.argv) != 3 or "@sha256:" not in sys.argv[1] or not re.fullmatch(r"[\w.-]+", sys.argv[2]):
    raise SystemExit(__doc__)
new, backup_dir = sys.argv[1], sys.argv[2]
cred = load_private_env("credenciais/Vetorial/vetorial.env", keys=["VETORIAL_PORTAINER_CREDENTIAL"])[
    "VETORIAL_PORTAINER_CREDENTIAL"
]

remote = r'''
import json,os,re,sys,urllib.request,urllib.error
p=json.load(sys.stdin);h={'Content-Type':'application/json'}
def req(path,method='GET',body=None):
    r=urllib.request.Request('http://127.0.0.1:9000/api'+path,data=None if body is None else json.dumps(body).encode(),headers=h,method=method)
    try:
        with urllib.request.urlopen(r,timeout=300) as x:return json.load(x)
    except urllib.error.HTTPError as e:raise SystemExit('Portainer HTTP '+str(e.code)) from None
c=p['credential']
if c.startswith('ptr_'):h['X-API-Key']=c
else:
    u,pw=c.split(':',1) if ':' in c else ('admin',c);h['Authorization']='Bearer '+req('/auth','POST',{'Username':u,'Password':pw})['jwt']
name='05_evo_processor'
s=[x for x in req('/stacks') if x['Name']==name];assert len(s)==1,s;s=s[0]
f=req('/stacks/'+str(s['Id'])+'/file')['StackFileContent']
pat=re.compile(r'(?:ghcr\.io/ricardoisus/evo-crm-community/evo-processor-vetorial|evoapicloud/evo-ai-processor-community)(?::[\w.-]+)?@sha256:[0-9a-f]{64}')
found=pat.findall(f);assert len(found)==1,found
d='/root/evo_crm/backups/'+p['backup'];os.makedirs(d,exist_ok=True)
open(d+'/'+name+'-compose.yml','w').write(f)
print('antes',found[0]);print('backup',d+'/'+name+'-compose.yml')
req('/stacks/'+str(s['Id'])+'?endpointId='+str(s['EndpointId']),'PUT',{'StackFileContent':f.replace(found[0],p['new']),'Env':s.get('Env',[]),'Prune':False,'PullImage':True})
print('atualizado',name,'->',p['new'])
'''
cmd = (
    'pid=$(docker inspect -f "{{.State.Pid}}" $(docker ps -q --filter name=portainer_portainer)); '
    "nsenter -t \"$pid\" -n python3 -c " + shlex.quote(remote)
)
r = subprocess.run(["ssh", "hetzner", cmd], input=json.dumps({"credential": cred, "new": new, "backup": backup_dir}), text=True)
sys.exit(r.returncode)
