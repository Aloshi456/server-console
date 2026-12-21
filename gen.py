import os, shutil, json
# Builds out/ServerConsole_Builder/ (the app folder) and out/ServerConsole_TestLab.html from src/.
B=os.path.dirname(os.path.abspath(__file__)); S=B+'/src'; O=B+'/out/ServerConsole_Builder'
rd=lambda p: open(p, encoding='utf-8').read()
ui=rd(S+'/ui_core.html')
os.makedirs(O, exist_ok=True)
py=rd(S+'/server_console_tmpl.py').replace('__UI_CORE__', ui).replace('__UI_ADMIN__', rd(S+'/ui_admin.html'))
open(O+'/server_console.py','w',encoding='utf-8',newline='\n').write(py)
for f in ['config.json']:
    shutil.copy(S+'/'+f, O+'/'+f)
for f in ['README.txt','build.bat','run.bat','requirements.txt']:           # Windows files: CRLF
    if os.path.exists(S+'/'+f):
        t=rd(S+'/'+f).replace('\r\n','\n').replace('\n','\r\n')
        open(O+'/'+f,'w',encoding='utf-8',newline='').write(t)
for f in ['ACTIONS.md','jumphost/sctl','jumphost/sctl.env.example']:      # Linux / docs: always LF
    if os.path.exists(S+'/'+f):
        os.makedirs(os.path.dirname(O+'/'+f), exist_ok=True)
        open(O+'/'+f,'w',encoding='utf-8',newline='\n').write(rd(S+'/'+f).replace('\r\n','\n'))
if os.path.exists(B+'/wheels'):
    shutil.copytree(B+'/wheels', O+'/wheels', dirs_exist_ok=True)
if os.path.exists(B+'/nuget/portable/python') and not os.path.exists(O+'/python'):
    shutil.copytree(B+'/nuget/portable/python', O+'/python')
cfg=json.load(open(S+'/config.json', encoding='utf-8'))

# out/ServerConsole_Server/: the same app, set up to be hosted for many technicians (each with their own login)
V=B+'/out/ServerConsole_Server'
os.makedirs(V+'/jumphost', exist_ok=True)
for f in ['server_console.py','run.bat','requirements.txt','ACTIONS.md','jumphost/sctl','jumphost/sctl.env.example']:
    shutil.copy(O+'/'+f, V+'/'+f)
for f in os.listdir(S+'/server'):                                          # Windows files: CRLF
    if not f.endswith('.json'):
        t=rd(S+'/server/'+f).replace('\r\n','\n').replace('\n','\r\n')
        open(V+'/'+f,'w',encoding='utf-8',newline='').write(t)
def shared(x):                                                             # ~/sctl is one person's home folder
    if isinstance(x,dict): return {k: shared(v) for k,v in x.items()}
    if isinstance(x,list): return [shared(v) for v in x]
    return x.replace('~/sctl/','/opt/sctl/') if isinstance(x,str) else x
over=json.loads(rd(S+'/server/hosting.json'))
web={'_help': cfg.get('_help',''), 'hosting': over['hosting']}
web.update({k:v for k,v in shared(cfg).items() if k!='_help'})
web['server']=over['server']
web['app']={k:v for k,v in web['app'].items() if 'technicians' not in k and k not in ('port','open_browser')}
open(V+'/config.json','w',encoding='utf-8',newline='\n').write(json.dumps(web, indent=2, ensure_ascii=False)+'\n')

lab=rd(S+'/testlab_tmpl.html').replace('__UI_CORE__', ui).replace('__SIM_JS__', rd(S+'/sim.js')).replace('__DEFAULT_CONFIG__', json.dumps(cfg, indent=1, ensure_ascii=False))
open(B+'/out/ServerConsole_TestLab.html','w',encoding='utf-8',newline='\n').write(lab)
open(O+'/ServerConsole_TestLab.html','w',encoding='utf-8',newline='\n').write(lab)
print('ok')
