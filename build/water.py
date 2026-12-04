import pyarrow.dataset as ds, pyarrow.fs as pafs, pyarrow.compute as pc, pyarrow.parquet as pq, os
fs=pafs.S3FileSystem(anonymous=True, region='us-west-2', proxy_options={'scheme':'http','host':'127.0.0.1','port':int(os.environ['HTTPS_PROXY'].rsplit(':',1)[1])})
W,S,E,N=85.18,27.55,85.55,27.82
d=ds.dataset('overturemaps-us-west-2/release/2026-11-18.0/theme=base/type=water/', filesystem=fs, format='parquet')
f=(pc.field('bbox','xmin')<E)&(pc.field('bbox','xmax')>W)&(pc.field('bbox','ymin')<N)&(pc.field('bbox','ymax')>S)
t=d.to_table(columns=['subtype','class','names','geometry'], filter=f); pq.write_table(t,'data/water.parquet'); print(t.num_rows)
import collections; print(collections.Counter(zip(t.column('subtype').to_pylist(), t.column('class').to_pylist())).most_common(12))
