// Shared by the transport and its independent meter. Keep the original reply immutable.
const canonical=s=>String(s??'').replace(/\s/g,'')
const passed=v=>v?.verification?.checks===undefined ||
  (Array.isArray(v.verification.checks)&&v.verification.checks.every(c=>c?.passed===true))
const failedStatus=(status,write)=>['queued','running','outcome_unknown','failed','cancelled'].includes(status)
  ?status:write?'outcome_unknown':'failed'

// operation_status uses the original operation_id as a lookup key, never for a mutation.
export const isWrite=(tool,fields)=>tool!=='kompas_operation_status'&&fields?.operation_id!=null

export function failureStatus(error,write){
  return error?.status==null&&!write?'unknown':failedStatus(error?.status,write)
}

function variableOK(a,f,rev){
  return a?.name===f.name && a.read_back_verified===true && a.rebuild_result===true &&
    Number.isInteger(rev) && (!Number.isInteger(f.expected_revision)||rev>f.expected_revision) &&
    (a.revision_after==null||a.revision_after===rev) &&
    (f.expression!=null ? canonical(a.expression_after)===canonical(f.expression) :
     Number.isFinite(a.value_after)&&Number.isFinite(f.value)&&Math.abs(a.value_after-f.value)<=1e-6)
}

export function validateReply(r,tool,fields={},toolError=false){
  const scenario=tool==='kompas_run_scenario'||(!tool&&Array.isArray(r?.result?.steps)&&
    (r.result.scenario_version===1||'failed_step' in r.result||r.result.steps.some(s=>s?.step_id!=null)))
  const run=scenario?r?.result:null
  const write=isWrite(tool,fields)||scenario
  function fail(code,step){
    const error=r?.error??step?.error??run?.error
    const original=r?.status
    const status=failedStatus(original,write)
    const effects=Array.isArray(run?.partial_effects)?run.partial_effects:[]
    const partial=effects.length||run?.partial_effects===true||r?.partial_effects===true?
      true:error?.partial_effects??null
    const bad=passed(r)?r?.result?.verification?.checks:r?.verification?.checks
    const reason=Array.isArray(bad)?bad.find(c=>c?.passed!==true)?.name:null
    throw Object.assign(Error([status,code,error?.code,error?.message,reason,step?.step_id].filter(Boolean).join(' ')),{
      code:r?.error?.code??code,status,response_status:original,operation_id:fields.operation_id??r?.operation_id,
      partial_effects:partial,retry_policy:error?.retry_policy??(status==='outcome_unknown'?'after_reconciliation':null),
      ...(scenario?{failed_step:run?.failed_step??step?.step_id??null,step_code:step?.error?.code??null,
        completed_effects:effects,restore:run?.restore??null,document_id_after:run?.document_id_after??null}:{})
    })
  }
  const steps=Array.isArray(run?.steps)?run.steps:[]
  const badStep=steps.find(s=>!s||s.status!=='succeeded'||s.error||!passed(s)||!passed(s.result))
  if(toolError||r?.status!=='succeeded'||r.error)fail('RESPONSE_ERROR',badStep)
  if(!passed(r))fail('VERIFICATION_FAILED',badStep)
  // A read of operation_status reports the original operation, not a new mutation.
  if(!scenario&&tool!=='kompas_operation_status'&&!passed(r.result))fail('VERIFICATION_FAILED')
  if(isWrite(tool,fields)){
    if(r.operation_id!=null&&r.operation_id!==fields.operation_id)fail('OPERATION_MISMATCH')
    if(fields.document_id&&r.document_id&&r.document_id!==fields.document_id&&!scenario)fail('DOCUMENT_MISMATCH')
  }
  if(tool==='kompas_set_variable'&&!variableOK(r.result,fields,r.revision_after))fail('CHECK_FAILED')
  // An operation_status read may legitimately describe a failed earlier operation.
  if(!scenario)return r
  if(run?.status!=='succeeded'||run.error||run.failed_step!=null||run.restore?.attempted||
      run.restore?.succeeded||!passed(run)||badStep||!steps.length)fail('SCENARIO_FAILED',badStep)
  if(run.document_id_after&&fields.document_id&&fields.checkpoint_policy!=='document_copy'&&
      run.document_id_after!==fields.document_id)fail('DOCUMENT_MISMATCH')
  if(run.operation_id&&fields.operation_id&&run.operation_id!==fields.operation_id)fail('OPERATION_MISMATCH')
  if(fields.checkpoint_policy!=='document_copy'&&fields.document_id&&
      [r.document_id,run.document_id].some(id=>id!=null&&id!==fields.document_id))fail('DOCUMENT_MISMATCH')
  const plan=fields.steps
  if(tool&&(!Array.isArray(plan)||plan.length!==steps.length))fail('SCENARIO_INCOMPLETE')
  const ids=new Set()
  for(const [i,s] of steps.entries()){
    const item=plan?.[i]
    if(!s||typeof s.step_id!=='string'||!s.step_id||ids.has(s.step_id)||
      (plan&&(!item||item.step_id!==s.step_id||item.tool!==s.tool)))fail('STEP_MISMATCH',s)
    ids.add(s.step_id)
    if(s.tool==='kompas_set_variable'){
      const a=s.result,f=item?.arguments
      if(a?.rebuild_result!==true||a.read_back_verified!==true)fail('STEP_UNVERIFIED',s)
      // References are evaluated by MCP. Only compare literal parameters here.
      if(f&&typeof f.name==='string'&&(typeof f.expression==='string'||Number.isFinite(f.value))&&
          !variableOK(a,f,s.revision_after??a.revision_after))fail('STEP_UNVERIFIED',s)
    }
  }
  return r
}

export function guard(raw,tool,fields){
  const r=raw.structuredContent??JSON.parse(raw.content[0].text)
  return validateReply(r,tool,fields,raw.isError)
}
