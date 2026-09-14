"""Local speaker templates. Labeled matches inform decisions, never authentication."""
import hashlib,json,os,threading
from pathlib import Path
import numpy as np
from cryptography.fernet import Fernet
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import text
from app.db import Session
from app.models import Family
from app.dashboard import authenticated,browser_request

router=APIRouter();deps=[Depends(authenticated),Depends(browser_request)]
MODEL='campplus-zh-16k-v1'
lock=threading.Lock();extractor=None

def cipher():return Fernet(Path(os.getenv('VOICEPRINT_KEY_FILE','/run/secrets/voiceprint_key')).read_bytes().strip())
def seal(v):return cipher().encrypt(json.dumps(v).encode()).decode()
def unseal(v):return json.loads(cipher().decrypt(v.encode()))

def embedding(data):
    global extractor
    from app.recording import decode
    audio=decode(data)
    frames=audio[:len(audio)//320*320].reshape(-1,320)
    rms=np.sqrt(np.mean(frames**2,axis=1))
    voiced=frames[rms>.012].reshape(-1)
    if len(voiced)<16000*3:raise HTTPException(422,'请连续说3秒以上清晰语音，避免多人同时说话')
    if np.mean(np.abs(audio)>.98)>.01:raise HTTPException(422,'录音削波，请稍微远离麦克风重新录制')
    with lock:
        if extractor is None:
            import sherpa_onnx
            cfg=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model='/opt/voiceprint/speaker.onnx',num_threads=2,provider='cpu')
            if not cfg.validate():raise HTTPException(503,'声纹模型尚未就绪')
            extractor=sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        stream=extractor.create_stream();stream.accept_waveform(sample_rate=16000,waveform=voiced);stream.input_finished()
        if not extractor.is_ready(stream):raise HTTPException(422,'有效语音不足')
        v=np.array(extractor.compute(stream),dtype=float);norm=np.linalg.norm(v)
        if not np.isfinite(v).all() or norm<1e-6:raise HTTPException(422,'声纹特征无效')
        return (v/norm).tolist()

def owned(s,fid,pid):
    row=s.execute(text('SELECT * FROM voiceprints WHERE id=:id AND family_id=:fid FOR UPDATE'),{'id':pid,'fid':fid}).mappings().first()
    if not row:raise HTTPException(404,'声纹档案不存在')
    return row

class Enroll(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    name:str=Field(min_length=1,max_length=80)
    consent:bool

@router.post('/dashboard/families/{fid}/voiceprints',dependencies=deps)
def create(fid:int,p:Enroll):
    if not p.consent:raise HTTPException(422,'请先由登记者知情同意；儿童由监护人确认')
    with Session.begin() as s:
        if not s.get(Family,fid):raise HTTPException(404,'家庭不存在')
        count=s.execute(text('SELECT count(*) FROM voiceprints WHERE family_id=:fid'),{'fid':fid}).scalar()
        if count>=12:raise HTTPException(422,'最多登记12位，请先清理旧档案')
        old=s.execute(text('SELECT id FROM voiceprints WHERE family_id=:fid AND name=:name'),{'fid':fid,'name':p.name}).scalar()
        if old:raise HTTPException(409,'该名称已登记，请选已有档案继续或删除重录')
        pid=s.execute(text('INSERT INTO voiceprints(family_id,name,model_id,templates,sample_hashes) VALUES(:fid,:name,:model,:v,\'[]\') RETURNING id'),{'fid':fid,'name':p.name,'model':MODEL,'v':seal([])}).scalar()
        return {'id':pid,'name':p.name,'samples':0,'enabled':False}

@router.get('/dashboard/families/{fid}/voiceprints',dependencies=deps)
def listing(fid:int):
    with Session() as s:
        if not s.get(Family,fid):raise HTTPException(404,'家庭不存在')
        rows=s.execute(text('SELECT id,name,example,labeled,enabled,jsonb_array_length(sample_hashes) AS samples,model_id FROM voiceprints WHERE family_id=:fid ORDER BY id'),{'fid':fid}).mappings().all()
        return {'collecting':collecting(s,fid),'profiles':[dict(r) for r in rows],'mode':'decision_identity','notice':'至少3段独立清晰语音；相似度不是正确概率，不改变账号权限'}

async def wav(request):
    if request.headers.get('content-type','').split(';')[0]!='audio/wav':raise HTTPException(415,'需要16kHz单声道WAV')
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>1024044:raise HTTPException(413,'单段最多32秒')
    return bytes(data)

@router.post('/dashboard/families/{fid}/voiceprints/{pid}/samples',dependencies=deps)
async def sample(fid:int,pid:int,request:Request):
    with Session() as s:owned(s,fid,pid)
    data=await wav(request)
    import asyncio
    vector=await asyncio.to_thread(embedding,data);digest=hashlib.sha256(data).hexdigest()
    with Session.begin() as s:
        row=owned(s,fid,pid);vectors=unseal(row['templates']);hashes=list(row['sample_hashes'])
        if digest in hashes:return {'samples':len(hashes),'enabled':row['enabled'],'duplicate':True}
        if row['model_id']!=MODEL:raise HTTPException(409,'模型版本已变，请重新登记')
        if len(vectors)>=5:raise HTTPException(422,'已保存5段，请删除档案后重新登记')
        if vectors and min(float(np.dot(vector,v)) for v in vectors)<.65:raise HTTPException(422,'与已有样本差异过大，请确认同一人单独录制')
        vectors.append(vector);hashes.append(digest)
        s.execute(text('UPDATE voiceprints SET templates=:v,sample_hashes=CAST(:h AS jsonb),enabled=:enabled WHERE id=:id'),{'v':seal(vectors),'h':json.dumps(hashes),'enabled':len(vectors)>=3,'id':pid})
        return {'samples':len(vectors),'enabled':len(vectors)>=3}

@router.delete('/dashboard/families/{fid}/voiceprints/{pid}',dependencies=deps)
def delete(fid:int,pid:int):
    with Session.begin() as s:
        owned(s,fid,pid);s.execute(text('DELETE FROM voiceprints WHERE id=:id'),{'id':pid})
    return {'ok':True}

def identify(fid,data):
    unknown={'status':'unknown','name':None,'reason':'no_enrolled_profiles'}
    with Session() as s:
        rows=s.execute(text('SELECT name,templates FROM voiceprints WHERE family_id=:fid AND enabled=true AND labeled=true AND model_id=:model'),{'fid':fid,'model':MODEL}).mappings().all()
    if not rows:return unknown
    try:
        vector=embedding(data);scores=[]
        for row in rows:
            scores.append((min(float(np.dot(vector,v)) for v in unseal(row['templates'])),row['name']))
        scores.sort(reverse=True);best=scores[0];margin=best[0]-(scores[1][0] if len(scores)>1 else 0)
        if best[0]<.8 or margin<.15:return dict(unknown,reason='weak_or_ambiguous_match')
        return {'status':'recognized','name':best[1],'similarity':round(best[0],3),'identity_for_decisions':True,'authentication':False}
    except HTTPException:return dict(unknown,reason='audio_quality_insufficient')
    except Exception:return dict(unknown,reason='recognition_unavailable')

def collecting(s,fid):
    from app.models import SceneState
    row=s.get(SceneState,fid)
    return bool(row and row.data.get('voiceprint_collecting',False))

class Collection(BaseModel):
    enabled:bool
    consent:bool=False

@router.put('/dashboard/families/{fid}/voiceprints-collection',dependencies=deps)
def collection(fid:int,p:Collection):
    if p.enabled and not p.consent:raise HTTPException(422,'请确认在场家人知情，儿童由监护人确认')
    from app.scene_care import locked
    with Session.begin() as s:
        row,data=locked(s,fid);data['voiceprint_collecting']=p.enabled;row.data=data
    return {'enabled':p.enabled}

@router.put('/dashboard/families/{fid}/voiceprints/{pid}/label',dependencies=deps)
def label(fid:int,pid:int,p:Enroll):
    if not p.consent:raise HTTPException(422,'请确认此声音与姓名的对应关系')
    with Session.begin() as s:
        row=owned(s,fid,pid)
        if len(row['sample_hashes'])<3:raise HTTPException(422,'至少收集3段独立样本再标注，避免固定不稳定的声音组')
        other=s.execute(text('SELECT id FROM voiceprints WHERE family_id=:fid AND name=:name AND id<>:id'),{'fid':fid,'name':p.name,'id':pid}).scalar()
        if other:raise HTTPException(409,'名称已使用，请先检查是否需要重新分组')
        s.execute(text('UPDATE voiceprints SET name=:name,labeled=true WHERE id=:id'),{'name':p.name,'id':pid})
    return {'ok':True}

def observe(fid,data):
    with Session() as s:
        if not collecting(s,fid):return {'status':'disabled','name':None}
    try:vector=embedding(data)
    except HTTPException:return {'status':'unknown','name':None,'reason':'audio_quality_insufficient'}
    except Exception:return {'status':'unknown','name':None,'reason':'model_unavailable'}
    digest=hashlib.sha256(data).hexdigest()
    try:
        with Session.begin() as s:
            s.execute(text('SELECT id FROM families WHERE id=:fid FOR UPDATE'),{'fid':fid})
            if not collecting(s,fid):return {'status':'disabled','name':None}
            rows=s.execute(text('SELECT * FROM voiceprints WHERE family_id=:fid AND model_id=:model'),{'fid':fid,'model':MODEL}).mappings().all()
            scored=sorted([(min(float(np.dot(vector,v)) for v in unseal(r['templates'])),r) for r in rows if r['sample_hashes']],key=lambda x:x[0],reverse=True)
            if scored and scored[0][0]>=.8:
                if len(scored)>1 and scored[0][0]-scored[1][0]<.15:return {'status':'unknown','name':None,'reason':'ambiguous_clusters'}
                score,row=scored[0];vectors=unseal(row['templates']);hashes=list(row['sample_hashes'])
                # Confirmed identities never automatically absorb more templates.
                if not row['labeled'] and digest not in hashes and len(vectors)<5:
                    vectors.append(vector);hashes.append(digest)
                    s.execute(text('UPDATE voiceprints SET templates=:v,sample_hashes=CAST(:h AS jsonb),enabled=:enabled WHERE id=:id'),{'v':seal(vectors),'h':json.dumps(hashes),'enabled':len(vectors)>=3,'id':row['id']})
                return {'status':'recognized' if row['labeled'] and len(vectors)>=3 else 'unlabeled','cluster_id':row['id'],'name':row['name'],'similarity':round(score,3),'identity_for_decisions':bool(row['labeled'] and len(vectors)>=3),'authentication':False}
            if scored and scored[0][0]>.6:return {'status':'unknown','name':None,'reason':'uncertain_do_not_create_cluster'}
            if len(rows)>=12:return {'status':'unknown','name':None,'reason':'cluster_limit'}
            number=s.execute(text("SELECT nextval(pg_get_serial_sequence('voiceprints','id'))")).scalar()
            name='声音 '+str(number)
            s.execute(text('INSERT INTO voiceprints(id,family_id,name,model_id,templates,sample_hashes) VALUES(:id,:fid,:name,:model,:v,CAST(:h AS jsonb))'),{'id':number,'fid':fid,'name':name,'model':MODEL,'v':seal([vector]),'h':json.dumps([digest])})
            return {'status':'unlabeled','cluster_id':number,'name':name,'authoritative':False}
    except Exception:return {'status':'unknown','name':None,'reason':'storage_unavailable'}

def issue_evidence(fid,transcript,result):
    if result.get('status')!='recognized':return None
    payload={'family_id':fid,'cluster_id':result['cluster_id'],'name':result['name'],'text_hash':hashlib.sha256(transcript.encode()).hexdigest()}
    return seal(payload)

def resolve_evidence(fid,transcript,evidence):
    """Only backend audio findings, tied to text and current non-revoked label."""
    if not evidence:return None
    try:
        import base64
        if base64.urlsafe_b64encode(base64.urlsafe_b64decode(evidence)).decode()!=evidence:return None
        payload=json.loads(cipher().decrypt(evidence.encode(),ttl=600))
        if payload['family_id']!=fid or payload['text_hash']!=hashlib.sha256(transcript.encode()).hexdigest():return None
        with Session() as s:
            row=s.execute(text('SELECT name,labeled,enabled,model_id FROM voiceprints WHERE id=:id AND family_id=:fid'),{'id':payload['cluster_id'],'fid':fid}).mappings().first()
            if not row or not row['labeled'] or not row['enabled'] or row['model_id']!=MODEL or row['name']!=payload['name']:return None
            from app.models import Member
            from sqlalchemy import select
            members=s.scalars(select(Member).where(Member.family_id==fid,Member.name==row['name'],Member.active.is_(True))).all()
            return {'name':row['name'],'member_id':members[0].id if len(members)==1 else None,'basis':'labeled_voiceprint','authentication':False,'cluster_id':payload['cluster_id']}
    except Exception:return None
