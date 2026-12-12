"""Lab Spring Boot/Kubernetes réel, limité au namespace spring-boot-lab."""
from pathlib import Path
from datetime import datetime, timezone
import argparse
import json
import socket
import subprocess
import time
import urllib.request

parser=argparse.ArgumentParser()
parser.add_argument('--kubectl',default='kubectl')
parser.add_argument('--kubeconfig',required=True)
parser.add_argument('--context',default='codex-spring-k8s')
parser.add_argument('--proofs',required=True)
a=parser.parse_args()
ROOT=Path(__file__).resolve().parent
P=Path(a.proofs).resolve(); P.mkdir(parents=True,exist_ok=True)
BASE=[a.kubectl,'--kubeconfig',a.kubeconfig,'--context',a.context,'-n','spring-boot-lab']
images=json.loads((ROOT/'images.json').read_text())
V1,V2=images['v1'],images['v2']
DEP='spring-boot-deployment'
transcript=P/'commandes-et-resultats.log'
transcript.write_text('',encoding='utf-8')

def log(s):
    print(s,flush=True)
    with transcript.open('a',encoding='utf-8') as f: f.write(s+'\n')

def k(*cmd,check=True,record=True,timeout=390):
    if record: log('\n$ kubectl --context '+a.context+' -n spring-boot-lab '+' '.join(cmd))
    p=subprocess.run(BASE+list(cmd),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
    if record: log(p.stdout.rstrip()+'\n'+p.stderr.rstrip())
    if check and p.returncode: raise RuntimeError('kubectl: '+' '.join(cmd)+'\n'+p.stderr+p.stdout)
    return p

def obj(*cmd): return json.loads(k(*cmd,'-o','json',record=False).stdout)
def save(name,d): (P/name).write_text(json.dumps(d,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')

def ready(count,image,seconds=330):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        pods=obj('get','pods','-l','app=spring-boot-app')['items']
        active=[p for p in pods if not p['metadata'].get('deletionTimestamp')]
        if len(active)==count and all(p['spec']['containers'][0]['image']==image and
             any(c['type']=='Ready' and c['status']=='True' for c in p['status'].get('conditions',[])) for p in active):
            return active
        time.sleep(2)
    raise RuntimeError('Nombre de Pods/image/Ready non atteint')

def snap(prefix):
    save(prefix+'-deployment.json',obj('get','deployment',DEP))
    save(prefix+'-pods.json',obj('get','pods','-l','app=spring-boot-app'))
    save(prefix+'-endpointslices.json',obj('get','endpointslices','-l','kubernetes.io/service-name=spring-boot-service'))
    k('get','deployments,pods,services','-o','wide')

class Forward:
    def __enter__(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1',0)); self.port=s.getsockname()[1]
        self.output=(P/'port-forward.log').open('a',encoding='utf-8')
        self.p=subprocess.Popen(BASE+['port-forward','service/spring-boot-service',str(self.port)+':80','--address=127.0.0.1'],stdout=self.output,stderr=subprocess.STDOUT)
        end=time.monotonic()+60
        while time.monotonic()<end:
            try: self.get('/petclinic/actuator/health/readiness'); return self
            except OSError: time.sleep(1)
        self.__exit__(); raise RuntimeError('Port-forward indisponible')
    def get(self,path):
        with urllib.request.urlopen('http://127.0.0.1:'+str(self.port)+path,timeout=10) as r:
            assert r.status==200
            return json.load(r)
    def check(self,version):
        owners=self.get('/petclinic/api/owners'); vets=self.get('/petclinic/api/vets')
        assert len(owners)==10 and len(vets)==6
        assert self.get('/petclinic/actuator/health/liveness')['status']=='UP'
        assert self.get('/petclinic/actuator/health/readiness')['status']=='UP'
        info=self.get('/petclinic/actuator/info')
        assert info['build']['version']==version,info
        return {'httpStatus':200,'owners':len(owners),'vets':len(vets),'version':version,'liveness':'UP','readiness':'UP'}
    def __exit__(self,*exc):
        self.p.terminate()
        try: self.p.wait(timeout=10)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        self.output.close()

PROBE_IMAGE='nginx:stable-alpine@sha256:f0727776f9401cbf050049551a438f4a5343b007220b14c9432af54a0bb9a849'
def probe_start(name):
    code='errors=0; i=0; while [ "$i" -lt 2400 ]; do if wget -q -T 3 -O /dev/null http://spring-boot-service.spring-boot-lab.svc.cluster.local/petclinic/api/owners; then echo HTTP_OK; else echo HTTP_ERROR; errors=$((errors+1)); fi; i=$((i+1)); if [ -f /tmp/stop ] && [ "$i" -ge 100 ]; then break; fi; sleep 0.25; done; echo ERRORS=$errors; test "$errors" -eq 0'
    k('run',name,'--image='+PROBE_IMAGE,'--restart=Never','--labels=role=probe','--command','--','sh','-c',code)
    k('wait','--for=jsonpath={.status.phase}=Running','pod/'+name,'--timeout=120s')
    time.sleep(1)

def probe_stop(name,prefix):
    k('exec',name,'--','touch','/tmp/stop')
    end=time.monotonic()+60
    while time.monotonic()<end:
        state=obj('get','pod',name)['status']['phase']
        if state in {'Succeeded','Failed'}: break
        time.sleep(1)
    output=k('logs',name).stdout
    (P/(prefix+'-http.log')).write_text(output,encoding='utf-8')
    assert state=='Succeeded' and 'ERRORS=0' in output
    count=output.count('HTTP_OK'); assert count>=100
    k('delete','pod',name,'--wait=true')
    return {'successfulRequests':count,'failedRequests':0}

log('Lab Spring Boot Kubernetes — '+datetime.now(timezone.utc).isoformat())
save('00-versions.json',obj('version'))
save('01-nodes.json',obj('get','nodes'))
k('cluster-info'); k('get','nodes','-o','wide')
if k('get','namespace','spring-boot-lab','--ignore-not-found',record=False).stdout.strip():
    raise RuntimeError('Namespace du lab déjà présent : ne pas remplacer son état sans nettoyage explicite.')
k('apply','-f',str(ROOT/'namespace.yaml'))
k('apply','-f',str(ROOT/'deployment.yaml'),'-f',str(ROOT/'service.yaml'))
k('rollout','status','deployment/'+DEP,'--timeout=330s')
initial=ready(2,V1)
snap('02-initial-2')
with Forward() as f: initial_http=f.check('3.4.3')
save('03-api-v1.json',initial_http)
logs=k('logs','-l','app=spring-boot-app','--tail=80','--prefix=true').stdout
(P/'03-logs-spring-v1.log').write_text(logs,encoding='utf-8')
assert 'Started PetClinicApplication' in logs

k('scale','deployment',DEP,'--replicas=5')
k('rollout','status','deployment/'+DEP,'--timeout=330s'); ready(5,V1)
snap('04-scale-5')
k('scale','deployment',DEP,'--replicas=2')
k('rollout','status','deployment/'+DEP,'--timeout=180s'); ready(2,V1)
snap('05-scale-2')

probe_start('probe-rolling')
k('apply','-f',str(ROOT/'deployment-v2.yaml'))
k('rollout','status','deployment/'+DEP,'--timeout=330s'); updated=ready(2,V2)
rolling=probe_stop('probe-rolling','06-rolling')
snap('06-v2')
with Forward() as f: save('06-api-v2.json',f.check('4.0.2'))

probe_start('probe-broken')
k('apply','-f',str(ROOT/'deployment-broken.yaml'))
failed=k('rollout','status','deployment/'+DEP,'--timeout=150s',check=False,timeout=180)
assert failed.returncode!=0,'La mauvaise image ne devrait pas aboutir'
bad=obj('get','deployment',DEP)
assert any(c['type']=='Progressing' and c['reason']=='ProgressDeadlineExceeded' for c in bad['status']['conditions']),bad['status']['conditions']
bad_pods=obj('get','pods','-l','app=spring-boot-app')['items']
reasons=[c.get('state',{}).get('waiting',{}).get('reason') for p in bad_pods for c in p['status'].get('containerStatuses',[])]
assert any(r in {'ErrImagePull','ImagePullBackOff'} for r in reasons),reasons
healthy=[p for p in bad_pods if not p['metadata'].get('deletionTimestamp') and p['spec']['containers'][0]['image']==V2 and
         any(c['type']=='Ready' and c['status']=='True' for c in p['status'].get('conditions',[]))]
assert len(healthy)==2
snap('07-broken')
k('get','events','--field-selector','type=Warning','--sort-by=.metadata.creationTimestamp')
save('07-warning-events.json',obj('get','events','--field-selector','type=Warning'))
with Forward() as f: save('07-service-malgre-echec.json',f.check('4.0.2'))

k('rollout','undo','deployment/'+DEP)
k('rollout','status','deployment/'+DEP,'--timeout=180s'); ready(2,V2)
k('patch','deployment',DEP,'--type=merge','-p',json.dumps({'spec':{'progressDeadlineSeconds':300}}))
failure_http=probe_stop('probe-broken','08-echec-et-rollback')
with Forward() as f: final_http=f.check('4.0.2')
save('08-api-apres-rollback.json',final_http)
snap('08-final')
k('rollout','history','deployment/'+DEP)
k('get','events','--sort-by=.metadata.creationTimestamp')
save('09-events.json',obj('get','events'))
final=obj('get','deployment',DEP)
assert all(p['spec']['containers'][0]['image']==V2 for p in ready(2,V2))
container=final['spec']['template']['spec']['containers'][0]
assert all(name in container for name in ['startupProbe','livenessProbe','readinessProbe'])
result={'date':datetime.now(timezone.utc).isoformat(),'context':a.context,'namespace':'spring-boot-lab',
 'application':'Spring PetClinic REST','v1':V1,'v2':V2,'registry':'Docker Hub public existant, aucune publication personnelle nécessaire',
 'initialReplicas':2,'scaling':[2,5,2],'initialApi':initial_http,'rollingUpdate':rolling,
 'brokenVersion':{'observedReasons':[r for r in reasons if r],'progressCondition':'ProgressDeadlineExceeded','healthyV2PodsKept':2},
 'duringFailureAndRollback':failure_http,'rollbackApi':final_http,'finalReplicas':2,'finalImage':V2,
 'probes':['startupProbe','livenessProbe','readinessProbe'],'service':{'type':'NodePort','port':80,'targetPort':8080,'nodePort':30080},
 'limits':['Cluster à un seul noeud : pas de haute disponibilité face à une panne de noeud.',
           'Bases H2 en mémoire indépendantes dans les Pods ; les tests API sont en lecture seule.',
           'Les succès HTTP observés ne garantissent pas une disponibilité absolue.']}
save('LAB-RESULTATS.json',result)
(ROOT/'LAB-RESULTATS.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
log('\nLAB TERMINE : '+json.dumps(result,ensure_ascii=False))
