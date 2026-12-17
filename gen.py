import os, shutil, json
# Builds out/ServerConsole_Builder/ (the app folder) and out/ServerConsole_TestLab.html from src/.
B=os.path.dirname(os.path.abspath(__file__)); S=B+'/src'; O=B+'/out/ServerConsole_Builder'
rd=lambda p: open(p, encoding='utf-8').read()
ui=rd(S+'/ui_core.html')
os.makedirs(O, exist_ok=True)
py=rd(S+'/server_console_tmpl.py').replace('__UI_CORE__', ui)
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
lab=rd(S+'/testlab_tmpl.html').replace('__UI_CORE__', ui).replace('__SIM_JS__', rd(S+'/sim.js')).replace('__DEFAULT_CONFIG__', json.dumps(cfg, indent=1, ensure_ascii=False))
open(B+'/out/ServerConsole_TestLab.html','w',encoding='utf-8',newline='\n').write(lab)
open(O+'/ServerConsole_TestLab.html','w',encoding='utf-8',newline='\n').write(lab)
print('ok')
