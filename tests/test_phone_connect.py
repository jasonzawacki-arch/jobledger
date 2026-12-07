import json, shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAVE_FAILED = "This phone could not save the server address. Free some space or allow site data, then try again."

# Runs the real src/engine/phone-setup.ts in node. Its three local imports (the phone engine, the store and the
# sync) are stubbed; storage, fetch and location are fakes. Prints one JSON object with what each case saw.
HARNESS = r'''const ts=require('typescript'),fs=require('node:fs');
const js=ts.transpileModule(fs.readFileSync(process.argv[1],'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
function run(storageImpl, fetchOk){
  const seen={fetched:[],installed:false};
  const win={fetch:async(url)=>{seen.fetched.push(String(url));return {ok:fetchOk,json:async()=>({ok:true})};}};
  const stubs={'./local':{install:()=>{seen.installed=true;},Engine:class{}},'./store':{load:async()=>({}),save:async()=>{}},
    './phone-sync':{Tracker:class{async start(){}saved(){return false;}restored(){}},startSync:()=>null}};
  const mod={exports:{}};
  new Function('require','exports','module','window','location','localStorage','document',js)(
    (n)=>{ if(!(n in stubs)) throw new Error('unexpected import '+n); return stubs[n]; },
    mod.exports, mod, win, new URL('https://phone.example/app/'), storageImpl, {addEventListener(){},body:null});
  return {mod:mod.exports, win, seen};
}
function map(){ const m=new Map(); return {getItem:(k)=>m.has(k)?m.get(k):null, setItem:(k,v)=>m.set(k,String(v)), removeItem:(k)=>m.delete(k), m}; }
function quota(){ const s=map(); s.setItem=()=>{ const e=new Error('The quota has been exceeded.'); e.name='QuotaExceededError'; throw e; }; return s; }
(async()=>{
  const out={};
  const good=map(); const a=run(good,true);
  await a.mod.connectServer('  https://jobs.example.net/jl//  ');
  out.working={stored:good.getItem('jobledger.server'), fetched:a.seen.fetched};
  const bad=quota(); const b=run(bad,true);
  let err=null; try{ await b.mod.connectServer('https://jobs.example.net'); }catch(e){ err=String(e&&e.message); }
  out.quota={error:err, stored:bad.getItem('jobledger.server'), remote:b.win.__JL_REMOTE__ ?? null, installed:b.seen.installed};
  process.stdout.write(JSON.stringify(out));
})().catch(e=>{ process.stderr.write(String(e&&e.stack||e)); process.exit(1); });
'''


class PhoneConnect(unittest.TestCase):
    """connectServer on the phone (src/engine/phone-setup.ts), run in node with storage that works and with storage
    that refuses the write (QuotaExceededError)."""
    def setUp(self):
        self.node = shutil.which("node")
        if not self.node or not (ROOT / "node_modules" / "typescript").is_dir():
            self.skipTest("node or the typescript package is not installed")

    def test_connect_with_storage_stores_origin_and_path_without_trailing_slash(self):
        out = self.run_harness()
        self.assertEqual(out["working"]["stored"], "https://jobs.example.net/jl")
        self.assertEqual(out["working"]["fetched"], ["https://jobs.example.net/jl/api/health"])

    def test_storage_refusing_the_write_says_so_and_stays_on_the_phone(self):
        out = self.run_harness()
        self.assertEqual(out["quota"]["error"], SAVE_FAILED)
        self.assertIsNone(out["quota"]["stored"])
        self.assertIsNone(out["quota"]["remote"])  # the app did not switch to the server
        self.assertTrue(out["quota"]["installed"])  # the app runs on the phone's own data

    def run_harness(self):
        proc = subprocess.run([self.node, "-e", HARNESS, str(ROOT / "src/engine/phone-setup.ts")],
                              capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)
