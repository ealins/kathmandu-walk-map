import pyarrow.dataset as ds, pyarrow.fs as pafs, pyarrow.compute as pc, pyarrow.parquet as pq, time, os
t=time.time()
fs=pafs.S3FileSystem(anonymous=True, region='us-west-2', proxy_options=os.environ['HTTPS_PROXY'].replace('http://','') and {'scheme':'http','host':'127.0.0.1','port':int(os.environ['HTTPS_PROXY'].rsplit(':',1)[1].strip('/'))})
W,S,E,N=85.18,27.55,85.55,27.82
d=ds.dataset('overturemaps-us-west-2/release/2026-11-18.0/theme=transportation/type=segment/', filesystem=fs, format='parquet')
print(d.schema.names)
f=(pc.field('bbox','xmin')<E)&(pc.field('bbox','xmax')>W)&(pc.field('bbox','ymin')<N)&(pc.field('bbox','ymax')>S)&(pc.field('subtype')=='road')
cols=['id','class','subclass','connectors','road_flags','access_restrictions','names','geometry','bbox']
tbl=d.to_table(columns=cols, filter=f)
pq.write_table(tbl,'data/segments.parquet')
print(tbl.num_rows, time.time()-t)
