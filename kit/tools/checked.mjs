// Opt-in client for automated acceptance. runTool keeps its data-returning contract.
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {existsSync, readFileSync} from 'node:fs'
import {dirname, join, resolve} from 'node:path'
import {runTool} from './commands.mjs'

const sha = bytes => createHash('sha256').update(bytes).digest('hex')
const hash = file => sha(readFileSync(file))
const parse = bytes => JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/,''))
const finite = n => Number.isFinite(n) && n >= 0
function path(cwd, name) {
  assert(typeof name==='string' && name.trim(), 'Expected a file or folder name')
  return resolve(cwd,name)
}

function invoke(tool,args,cwd,out,status,code) {
  assert(!existsSync(out),'Use a fresh output directory')
  const result=runTool(tool,[...args,'--out',out],{cwd})
  if (result.code!==code || result.status!==status) {
    const detail=result.reason || result.display_error || result.status
    throw Object.assign(new Error(tool+' expected '+status+', got '+result.code+': '+detail),{result})
  }
  const file=join(out,tool==='stepdiff'?'result.json':'report.json')
  const report=parse(readFileSync(file))
  assert.equal(report.status,status)
  assert.equal(report.version,result.version)
  return {result,report}
}

export function checkedStepdiff(a,b,options) {
  const {cwd=process.cwd(),out,expect='same',jsonOnly=false,sectionZ}=options
  assert(Object.keys(options).every(k=>['cwd','out','expect','jsonOnly','sectionZ'].includes(k)))
  assert(['same','different','translated'].includes(expect),'Expected an exact STEP comparison status')
  assert(typeof jsonOnly==='boolean' && (sectionZ===undefined || !jsonOnly && Number.isFinite(sectionZ)))
  const inputs=[path(cwd,a),path(cwd,b)]
  const before=inputs.map(hash)
  const target=path(cwd,out)
  const args=[...inputs]
  if (jsonOnly) args.push('--json-only')
  if (sectionZ!==undefined) args.push('--section-z',String(sectionZ))
  const {report:r,result}=invoke('stepdiff',args,cwd,target,expect,expect==='same'?0:1)
  assert.deepEqual(inputs.map(hash),before,'STEP changed during comparison')
  assert.deepEqual([r.a.sha256,r.b.sha256],before,'STEP report does not match the inputs')
  assert.equal(r.units,'mm')
  assert.equal(r.equal_within_tolerance,expect==='same')
  assert(finite(r.symmetric_mm3) && r.symmetric_mm3===result.symmetric_mm3)
  assert.equal(r.symmetric_mm3 < r.tolerance_mm3,expect==='same')
  assert.equal(existsSync(join(target,'report.html')),!jsonOnly)
  if (sectionZ!==undefined) assert.equal(r.section_z_mm,sectionZ)
  return r
}

const pairKey = ids => JSON.stringify([...ids].sort())
function checkPhase(plan,phase,actual) {
  const group=phase ? plan.groups[phase.group] : [plan.motion.moving]
  const law=phase || plan.motion
  if (phase) {
    assert.equal(actual.id,phase.id)
    assert.equal(actual.group,phase.group)
    assert.deepEqual([...actual.moving].sort(),[...group].sort())
    assert.deepEqual([...actual.fixed].sort(),Object.keys(plan.parts).filter(k=>!group.includes(k)).sort())
  }
  assert.equal(actual.status,'clear_samples')
  const rules=new Map([...plan.pairs,...(phase?.overrides || [])].map(r=>[pairKey(r.ids),r]))
  const n=Object.keys(plan.parts).length
  assert.equal(rules.size,n*(n-1)/2)
  for(const p of actual.pairs) {
    const key=pairKey(p.ids), rule=rules.get(key)
    assert(rule && !rule.exclude && rules.delete(key),'Unexpected or excluded pair')
    for(const k of ['ids','min_mm','allow_touch']) assert.deepEqual(p[k],rule[k])
    assert.equal(p.status,'clear_samples')
    assert.deepEqual(p.unresolved,[])
    const active=p.ids.filter(k=>group.includes(k)).length===1
    assert.equal(p.active,active)
    assert.equal(p.samples[0].q,law.start)
    assert.equal(p.samples.at(-1).q,active?law.end:law.start)
    assert(p.samples.every(s=>s.bad===false && Number.isFinite(s.q) && finite(s.gap_mm) && s.volume_mm3===0))
  }
  assert.equal(rules.size,0,'Missing pair in motion report')
}

// This check deliberately accepts only a complete, clear, sampled run.
export function checkedMotion(file,options) {
  const {cwd=process.cwd(),out,planSha256}=options
  assert(Object.keys(options).every(k=>['cwd','out','planSha256'].includes(k)))
  const source=path(cwd,file), raw=readFileSync(source)
  assert.equal(sha(raw),planSha256,'Motion plan differs from the approved SHA-256')
  const plan=parse(raw)
  const files=Object.entries(plan.parts).map(([id,p])=>[id,path(dirname(source),p.step)])
  const before=files.map(([,f])=>hash(f))
  const {report:r}=invoke('motion',[source],cwd,path(cwd,out),'clear_samples',0)
  assert.equal(hash(source),planSha256,'Plan changed during check')
  assert.deepEqual(r.plan,plan)
  assert.equal(r.continuous_proof,false)
  assert.deepEqual(Object.keys(r.inputs).sort(),Object.keys(plan.parts).sort())
  assert.deepEqual(files.map(([,f])=>hash(f)),before,'STEP changed during check')
  assert.deepEqual(files.map(([id])=>r.inputs[id].sha256),before)
  if (plan.phases) {
    assert.deepEqual(r.gaps,[])
    assert.equal(r.phases.length,plan.phases.length)
    plan.phases.forEach((phase,i)=>checkPhase(plan,phase,r.phases[i]))
  } else checkPhase(plan,null,r)
  return r
}
