import os, shutil
B=os.path.dirname(os.path.abspath(__file__)); S=B+'/src'; O=B+'/out/ServerConsole_Builder'
ui=open(S+'/ui_core.html').read()
os.makedirs(O, exist_ok=True)
py=open(S+'/server_console_tmpl.py').read().replace('__UI_CORE__', ui)
open(O+'/server_console.py','w',newline='\n').write(py)
for f in ['config.json']:
    shutil.copy(S+'/'+f, O+'/'+f)
for f in ['README.txt','build.bat','run.bat','requirements.txt']:
    if os.path.exists(S+'/'+f):
        t=open(S+'/'+f).read().replace('\r\n','\n').replace('\n','\r\n')
        open(O+'/'+f,'w',newline='').write(t)
if os.path.exists(B+'/wheels'):
    shutil.copytree(B+'/wheels', O+'/wheels', dirs_exist_ok=True)
if os.path.exists(B+'/nuget/portable/python') and not os.path.exists(O+'/python'):
    shutil.copytree(B+'/nuget/portable/python', O+'/python')
import json
cfg=json.load(open(S+'/config.json'))
lab=open(S+'/testlab_tmpl.html').read().replace('__UI_CORE__', ui).replace('__SIM_JS__', open(S+'/sim.js').read()).replace('__DEFAULT_CONFIG__', json.dumps(cfg, indent=1))
open(B+'/out/ServerConsole_TestLab.html','w').write(lab)
open(O+'/ServerConsole_TestLab.html','w').write(lab)
print('ok')
