"""Start an isolated loopback preview of the committed integration candidate."""
from pathlib import Path
import argparse,asyncio,json,os,socket,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
CYCLE=ROOT.parent

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--data',type=Path,required=True);ap.add_argument('--info',type=Path,required=True);ap.add_argument('--port',type=int,default=18947);ap.add_argument('--allow-dirty',action='store_true');a=ap.parse_args()
 data=a.data.resolve();info=a.info.resolve()
 if not data.is_relative_to(CYCLE/'runtime') or data.is_relative_to(ROOT):ap.error('Private integration-cycle data only')
 if not info.is_relative_to(CYCLE/'runtime'):ap.error('Private runtime receipt only')
 if a.port in (8926,18946) or not 1024<=a.port<=65535:ap.error('A distinct preview port is required')
 def git(*args):return subprocess.check_output(['git','-C',str(ROOT),*args],text=True).strip()
 sha=git('rev-parse','HEAD');dirty=bool(git('status','--porcelain'))
 if dirty and not a.allow_dirty:ap.error('Qualification preview requires a clean committed source tree')
 os.umask(0o077);data.mkdir(parents=True,exist_ok=True);info.parent.mkdir(parents=True,exist_ok=True)
 os.environ.update(RADAR_DATA=str(data),RADAR_FACTORY=str(data/'factory'),RADAR_PORT=str(a.port),RADAR_AUTO_RUN='0',PYTHONDONTWRITEBYTECODE='1')
 sys.path.insert(0,str(ROOT))
 import server,uvicorn
 server.setup();server.SELF={}
 listener=socket.socket();listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
 listener.bind(('127.0.0.1',a.port));listener.listen(128)
 info.write_text(json.dumps(dict(schema='isolated-integration-preview/1',url='http://127.0.0.1:'+str(a.port),data=str(data),pid=os.getpid(),sha=sha,stage_dirty=dirty,deploy_authorized=False,bind='127.0.0.1',auto_run=False),ensure_ascii=False,indent=2)+'\n')
 print('Isolated preview bound to loopback; receipt '+str(info),flush=True)
 asyncio.run(uvicorn.Server(uvicorn.Config(server.app,access_log=False,proxy_headers=False,log_level='warning')).serve(sockets=[listener]))
if __name__=='__main__':main()
