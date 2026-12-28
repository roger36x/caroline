/** One private, authenticated loopback endpoint per native engine turn. */
import http from 'node:http';
import {timingSafeEqual} from 'node:crypto';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import {runtimeFor} from './freehand_pi.mjs';
import {requestFor, reply} from './enterprise_codec.mjs';

const limit=32*1024*1024;
function fail(res,status,message) {
  const error={type:'error',error:{type:'invalid_request_error',message}};
  if (res.headersSent) res.end(`event: error\ndata: ${JSON.stringify(error)}\n\n`);
  else res.writeHead(status,{'Content-Type':'application/json'}).end(JSON.stringify(error));
}

export function serverFor(config, runtime, model) {
  const claude=config.engine==='claude', originals=new Map();
  const expected=Buffer.from((claude?'':'Bearer ')+config.access);
  const path=claude?'/v1/messages':'/v1/responses';
  let busy=false, failed=false;
  const server=http.createServer(async (req,res)=>{
    const actual=Buffer.from(req.headers[claude?'x-api-key':'authorization'] || '');
    if (req.headers.host!==`127.0.0.1:${server.address().port}` || req.headers.origin ||
        actual.length!==expected.length || !timingSafeEqual(actual,expected)) return fail(res,403,'Unauthorized');
    if (req.method!=='POST' || req.url.split('?')[0]!==path) return fail(res,404,'Unsupported endpoint');
    if (busy || failed) return fail(res,400,'Enterprise request is busy or stopped');
    if (req.headers['content-encoding'] && req.headers['content-encoding'] !== 'identity')
      return fail(res,415,'Unsupported content encoding');
    busy=true;
    const abort=new AbortController();
    res.once('close',()=>{if (!res.writableEnded) abort.abort();});
    try {
      const chunks=[]; let size=0;
      for await (const chunk of req) {
        size+=chunk.length;
        if (size>limit) return fail(res,413,'Input too large');
        chunks.push(chunk);
      }
      const body=JSON.parse(Buffer.concat(chunks).toString('utf8'));
      if (body.model!==config.model || body.stream!==true) return fail(res,400,'Unsupported model or mode');
      let request;
      try { request=requestFor(body,model,config,originals); }
      catch { return fail(res,400,'Unsupported enterprise model input, history or tool format.'); }
      const {context,table,used}=request;
      const max=body.max_tokens ?? body.max_output_tokens;
      const opts={sessionId:config.sessionId,signal:abort.signal,
        reasoning:config.levels.includes(config.effort)?config.effort:config.levels.at(-1)};
      if (Number.isSafeInteger(max) && max>0) opts.maxTokens=Math.min(max,model.maxTokens || max);
      const stream=runtime.streamSimple(model,context,opts);
      let sequence=0;
      await reply(stream,config,table,originals,frame=>{
        if (abort.signal.aborted) throw new Error('cancelled');
        if (!res.headersSent) res.writeHead(200,{'Content-Type':'text/event-stream','Cache-Control':'no-store'});
        if (!claude) frame.sequence_number=sequence++;
        res.write(`event: ${frame.type}\ndata: ${JSON.stringify(frame)}\n\n`);
      },used);
      res.end();
    } catch {
      // Do not relay upstream error bodies, or retry a possibly dispatched request.
      failed=true; abort.abort();
      if (!res.destroyed) fail(res,400,'Enterprise model failed. Check access, input and tool compatibility.');
    } finally { busy=false; }
  });
  return server;
}

async function main() {
  const [root,,provider,,extension]=process.argv.slice(2);
  const lines=createInterface({input:process.stdin,crlfDelay:Infinity});
  lines.on('close',()=>process.exit(0));
  const config=JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
  if (!config.access || config.provider!==provider || !['claude','codex'].includes(config.engine)) throw new Error();
  const runtime=await runtimeFor(root,[extension]);
  const models=await runtime.getAvailable(provider,{signal:AbortSignal.timeout(15000)});
  const model=models.find(m=>m.provider===provider && `${provider}/${m.id}`===config.key);
  if (!model || model.contextWindow!==config.window || JSON.stringify(model.input)!==JSON.stringify(config.input))
    throw new Error('Model changed');
  const server=serverFor(config,runtime,model);
  server.listen(0,'127.0.0.1',()=>process.stdout.write(`${server.address().port}\n`));
}
if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) main().catch(()=>process.exit(1));
