import http from 'node:http';import fs from 'node:fs';import path from 'node:path';import {fileURLToPath} from 'node:url';
const root=path.join(path.dirname(fileURLToPath(import.meta.url)),'public'),port=+process.env.PORT||4173;
const T={'.html':'text/html; charset=utf-8','.js':'text/javascript','.json':'application/json','.mp4':'video/mp4','.css':'text/css'};
http.createServer((q,r)=>{
  let p;try{p=path.join(root,path.normalize(decodeURIComponent(q.url.split('?')[0])))}catch{r.writeHead(400).end();return}
  if(p!==root&&!p.startsWith(root+path.sep)){r.writeHead(403).end();return}
  if(p.endsWith(path.sep)||p===root)p=path.join(p,'index.html');
  fs.stat(p,(e,s)=>{
    if(e||!s.isFile()){r.writeHead(404).end('not found');return}
    const h={'Content-Type':T[path.extname(p)]||'application/octet-stream','Accept-Ranges':'bytes','Cache-Control':'no-cache'};
    const m=/^bytes=(\d*)-(\d*)$/.exec(q.headers.range||'');let a=0,b=s.size-1,c=200;
    if(m&&(m[1]||m[2])){if(m[1]){a=+m[1];if(m[2])b=Math.min(b,+m[2])}else a=Math.max(0,s.size-+m[2]);
      if(a>b){r.writeHead(416,{'Content-Range':`bytes */${s.size}`}).end();return}c=206;h['Content-Range']=`bytes ${a}-${b}/${s.size}`}
    h['Content-Length']=b-a+1;r.writeHead(c,h);if(q.method==='HEAD')return r.end();
    const f=fs.createReadStream(p,{start:a,end:b});f.on('error',()=>r.destroy());r.on('close',()=>f.destroy());f.pipe(r)})
}).listen(port,'127.0.0.1',()=>console.log(`Flight replay: http://localhost:${port}`));
