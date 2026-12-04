import pyarrow.parquet as pq, numpy as np, math, json, struct, rasterio
from shapely import wkb
from shapely.geometry import LineString
from shapely.ops import substring
W,S,E,N=85.20,27.58,85.52,27.80
LON0,LAT0=(W+E)/2,(S+N)/2
KX=math.cos(math.radians(LAT0))*111320.0; KY=110574.0
def proj(lon,lat): return ((lon-LON0)*KX,(lat-LAT0)*KY)
dem=rasterio.open('data/dem.tif'); Z=dem.read(1).astype(np.float32); from scipy.ndimage import uniform_filter; Z=uniform_filter(Z,size=3); T=~dem.transform
def elev(lon,lat):
    c,r=T*(lon,lat); c-=.5; r-=.5; c0=int(c); r0=int(r); fc=c-c0; fr=r-r0
    z=Z[r0:r0+2,c0:c0+2]
    return float(z[0,0]*(1-fc)*(1-fr)+z[0,1]*fc*(1-fr)+z[1,0]*(1-fc)*fr+z[1,1]*fc*fr)
def tob(s): return math.exp(-3.5*abs(s+0.05))/math.exp(-3.5*0.05)  # 1.0 on gentle downhill
rows=pq.read_table('data/segments.parquet').to_pylist()
SKIP={'motorway'}
MAJOR={'trunk','primary','secondary'}
CLS={'trunk':0,'primary':0,'secondary':1,'tertiary':2,'residential':3,'unclassified':3,'living_street':3,'service':4,'track':4,'unknown':4,'footway':5,'pedestrian':5,'path':5,'cycleway':5,'bridleway':5,'steps':6}
nid={}; nxy=[]; nmaj=[]
def node(cid,lon,lat):
    if cid not in nid:
        nid[cid]=len(nxy); nxy.append(proj(lon,lat)); nmaj.append(0)
    return nid[cid]
E_u=[];E_v=[];E_len=[];E_f=[];E_b=[];E_c=[];G_off=[0];G=[]
def foot_denied(ar):
    if not ar: return False
    for a in ar:
        w=a['when'] or {}
        if a['access_type']=='denied' and not w.get('heading') and not w.get('using') and not w.get('vehicle'):
            m=w.get('mode')
            if m is None or 'foot' in m:
                # unless foot explicitly allowed elsewhere
                if not any(b['access_type']=='allowed' and (b['when'] or {}).get('mode') and 'foot' in b['when']['mode'] for b in ar): return True
    return False
skipped=0
for r in rows:
    b=r['bbox']
    if b['xmax']<W or b['xmin']>E or b['ymax']<S or b['ymin']>N: continue
    if r['class'] in SKIP: skipped+=1; continue
    if r['road_flags'] and any('is_under_construction' in (x['values'] or []) for x in r['road_flags']): skipped+=1; continue
    if foot_denied(r['access_restrictions']): skipped+=1; continue
    g=wkb.loads(r['geometry'])
    if g.geom_type!='LineString': continue
    cons=sorted(r['connectors'] or [], key=lambda c:c['at'])
    if len(cons)<2: continue
    coords=np.array(g.coords)
    # metric lengths of pieces
    xy=np.array([proj(*c) for c in coords]); seg=np.hypot(*np.diff(xy,axis=0).T); cum=np.concatenate([[0],np.cumsum(seg)]); L=cum[-1]
    if L<=0: continue
    cls=CLS.get(r['class'],4)
    for a,bb in zip(cons[:-1],cons[1:]):
        d0,d1=a['at']*L,bb['at']*L
        if d1-d0<0.01: 
            continue
        # sub-polyline points
        inner=[i for i in range(len(cum)) if d0<cum[i]<d1]
        def pt(d):
            i=max(0,min(len(seg)-1,np.searchsorted(cum,d)-1)); t=(d-cum[i])/seg[i] if seg[i]>0 else 0
            return coords[i]+(coords[i+1]-coords[i])*t
        pts=[pt(d0)]+[coords[i] for i in inner]+[pt(d1)]
        u=node(a['connector_id'],*pts[0]); v=node(bb['connector_id'],*pts[-1])
        if u==v: continue
        # hills: sample every ~25 m
        ls=LineString([proj(*p) for p in pts]); length=ls.length
        n=max(1,int(length//25)); fwd=bwd=0.0
        ds_=[length*i/n for i in range(n+1)]
        zs=[]
        for d in ds_:
            p=ls.interpolate(d); zs.append(elev(p.x/KX+LON0,p.y/KY+LAT0))
        for i in range(n):
            dl=length/n; dz=zs[i+1]-zs[i]; s=dz/dl if dl>0 else 0
            fwd+=dl/tob(s); bwd+=dl/tob(-s)
        if cls==6: fwd*=1.0; bwd*=1.0
        if r['class'] in MAJOR: nmaj[u]=1; nmaj[v]=1
        E_u.append(u);E_v.append(v);E_len.append(length);E_f.append(fwd);E_b.append(bwd);E_c.append(cls)
        simp=LineString([proj(*p) for p in pts]).simplify(1.5)
        mid=list(simp.coords)[1:-1]
        G.extend(mid); G_off.append(len(G))
print('nodes',len(nxy),'edges',len(E_u),'geom pts',len(G),'skipped',skipped)
nN=len(nxy); nE=len(E_u)
# node elevation for display
with open('out/graph.bin','wb') as f:
    f.write(struct.pack('<4I',nN,nE,len(G),0))
    f.write(np.array(nxy,dtype=np.float32).tobytes())
    f.write(np.array(E_u,dtype=np.uint32).tobytes()); f.write(np.array(E_v,dtype=np.uint32).tobytes())
    f.write(np.array(E_len,dtype=np.float32).tobytes()); f.write(np.array(E_f,dtype=np.float32).tobytes()); f.write(np.array(E_b,dtype=np.float32).tobytes())
    f.write(np.array(G_off,dtype=np.uint32).tobytes())
    f.write(np.array(G,dtype=np.float32).reshape(-1).tobytes() if G else b'')
    f.write(np.array(E_c,dtype=np.uint8).tobytes()); f.write(np.array(nmaj,dtype=np.uint8).tobytes())
json.dump({'lon0':LON0,'lat0':LAT0,'kx':KX,'ky':KY,'bbox':[W,S,E,N]},open('out/meta.json','w'))
